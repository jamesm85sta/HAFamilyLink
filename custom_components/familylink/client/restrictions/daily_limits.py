"""Manager for Google Family Link daily time limits and bonus time.

This module provides the `DailyLimitManager` class, which is responsible for
translating Home Assistant service calls into complex Google API payloads. It
handles enabling or disabling standard daily limits, applying "today only"
overrides, updating permanent weekly limit schedules, and managing temporary
bonus time grants.
"""

import json
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.familylink.client import (
    base_manager,
    family_link_http_client,
    family_manager,
)
from custom_components.familylink.client.restrictions import slot_resolver
from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.exceptions import NetworkError

from ..utils import (
    people_url,
    validate_id,
)

_LOGGER = logging.getLogger(LOGGER_NAME)


class DailyLimitManager(base_manager.BaseManager):
    """Manager class for handling Family Link daily limits and bonus time overrides."""

    def __init__(
        self,
        hass: HomeAssistant,
        http_client: family_link_http_client.FamilyLinkHTTPClient,
        family_mng: family_manager.FamilyManager,
        slot_res: slot_resolver.SlotResolver,
    ):
        super().__init__(hass, http_client, family_mng)
        self.slot_res = slot_res

    async def async_enable_daily_limit(self, device_ids: str | list[str]) -> bool:
        """Enable the standard daily time limit policy.

        Args:
            device_ids: A Home Assistant device ID, a comma-separated string of IDs,
                a list of IDs, or the keyword 'all' to apply to all supervised children.

        Returns:
            True if the request was successful for all targeted accounts, False otherwise.
        """

        async def _action(account_id: str):
            url = people_url(account_id, "timeLimit:update")
            # Payload format: [null, account_id, [null, [[2, null, null, null]]], null, [1]]
            # Status 2 = enabled
            payload = json.dumps(
                [None, account_id, [None, [[2, None, None, None]]], None, [1]]
            )
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully enabled daily limit for devices: %s",
            _action,
            post_action=self.slot_res.clear_cache,
        )

    async def async_disable_daily_limit(self, device_ids: str | list[str]) -> bool:
        """Disable the standard daily time limit policy.

        Args:
            device_ids: A Home Assistant device ID, a comma-separated string of IDs,
                a list of IDs, or the keyword 'all' to apply to all supervised children.

        Returns:
            True if the request was successful for all targeted accounts, False otherwise.
        """

        async def _action(account_id: str):
            url = people_url(account_id, "timeLimit:update")
            # Payload format: [null, account_id, [null, [[1, null, null, null]]], null, [1]]
            # Status 1 = disabled
            payload = json.dumps(
                [None, account_id, [None, [[1, None, None, None]]], None, [1]]
            )
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully disabled daily limit for devices: %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def async_set_today_daily_limit_override(
        self,
        enabled: bool,
        device_ids: str | list[str],
        minutes: int = 0,
    ) -> bool:
        """Create a 'Today Only' override for a specific device's daily limit.

        Args:
            enabled: True to enforce a limit today, False to grant unlimited time today.
            device_ids: A Home Assistant device ID, a comma-separated string of IDs,
                a list of IDs, or the keyword 'all' to target devices.
            minutes: The secific daily limit in minutes to enforce if enabled is True.

        Returns:
            True if successful across all targeted devices.
        """
        state_flag = 2 if enabled else 1
        current_day = dt_util.now().isoweekday()

        async def _action(account_id: str, g_device_id: str):
            url = people_url(account_id, "timeLimitOverrides:batchCreate")
            day_uuids = await self.slot_res.get_daily_limit_uuids(account_id)
            slot_id = day_uuids.get(current_day)
            if not slot_id:
                raise ServiceValidationError(
                    f"Could not resolve the daily limit slot UUID for day {current_day}."
                )
            # fmt: off
            payload = json.dumps(
                [None,account_id,
                [[None,None,8,g_device_id,None,None,None,None,None,None,None,
                  [state_flag, minutes, slot_id],]]
                ,[1],]
            )

            _LOGGER.debug(
                "Setting today's daily limit override to %s mins (Enabled: %s) for device %s",
                minutes,enabled,g_device_id,)
            # fmt: on
            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_devices(
            device_ids,
            "Successfully applied daily limit for today: %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def async_set_weekly_daily_limits(
        self,
        device_ids: str | list[str],
        days: list[int],
        enabled: bool,
        minutes: int | None = None,
    ) -> bool:
        """Update the permanent weekly policy for daily limits.

        Args:
            device_ids: A Home Assistant device ID, a comma-separated string of IDs,
                a list of IDs, or the keyword 'all' to apply to all supervised children.
            days: A list of ISO weekdays (1=Monday, 7=Sunday) to apply the rule to.
            enabled: True to enforce a limit on these days, False to disable limits.
            minutes: The daily limit in minutes to assign to the specified days.

        Returns:
            True if successfully updated for all targets.
        """
        state_flag = 2 if enabled else 1

        async def _action(account_id: str):
            url = people_url(account_id, "timeLimit:update")
            day_uuids = await self.slot_res.get_daily_limit_uuids(account_id)
            # Build the payload arrays
            state_updates = []
            time_updates = []
            for day in days:
                slot_id = day_uuids.get(day)
                if not slot_id:
                    continue
                state_updates.append([slot_id, state_flag])
                if minutes is not None:
                    time_updates.append([slot_id, minutes])
            # Payload format requires time_updates to be appended ONLY if it contains data
            rule_updates = [2, None, state_updates]
            if time_updates:
                rule_updates.append(time_updates)
            payload = json.dumps([None, account_id, [None, [rule_updates]], None, [1]])
            _LOGGER.debug(
                "Updating weekly daily limits for %s days %s to %s mins (Enabled: %s)",
                account_id,
                days,
                minutes,
                enabled,
            )
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully set new weekly limit data for: %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def _async_execute_bonus_set(
        self, account_id: str, g_device_id: str, total_bonus_minutes: int
    ) -> None:
        """Internal helper: Executes a Type 10 Bonus request and invalidates cache."""
        bonus_seconds = total_bonus_minutes * 60
        # fmt: off
        payload = json.dumps(
            [None,account_id,
             [[None,None,10,g_device_id,None,None,None,None,None,None,None,None,
              [[str(bonus_seconds), 0]],]],[1],]
        )
        # fmt: on
        url = people_url(account_id, "timeLimitOverrides:batchCreate")
        await self.http_client.async_request("POST", url, data=payload)

    async def async_set_time_bonus(
        self, device_ids: str | list[str], total_bonus_minutes: int = 30
    ) -> bool:
        """Set an absolute amount of bonus time for a device.

        This replaces any existing bonus time on the device entirely. To match Google's
        safety behavior, it generates the new bonus first, then deletes the old one
        to prevent accidental device locking during the transition.

        Args:
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.
            total_bonus_minutes: Total minutes to grant.

        Returns:
            True if successfully set.
        """

        async def _action(account_id: str, g_device_id: str):
            # Grab existing data
            old_override_id = None
            bonus_data = await self.slot_res.async_get_active_bonus_info(
                g_device_id, account_id
            )
            if bonus_data and bonus_data.get("is_active"):
                old_override_id = bonus_data.get("override_id")
            await self._async_execute_bonus_set(
                account_id, g_device_id, total_bonus_minutes
            )
            if old_override_id:
                try:
                    url = (
                        people_url(account_id, f"timeLimitOverride/{old_override_id}")
                        + "?$httpMethod=DELETE"
                    )
                    await self.http_client.async_request("POST", url)
                    _LOGGER.debug("Cleaned up old bonus override %s", old_override_id)
                except NetworkError as err:
                    _LOGGER.warning(
                        "Failed to clean up old bonus %s: %s", old_override_id, err
                    )

        return await self._async_process_devices(
            device_ids,
            "Successfully applied bonus time to: %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def async_add_time_bonus(
        self, additional_minutes: int, device_ids: str | list[str]
    ) -> bool:
        """Add additional bonus time incrementally to an existing active bonus.

        Reads the current live countdown, calculates the new total, applies the
        new combined block, and cleans up the old UUID.

        Args:
            additional_minutes: Number of extra minutes to add.
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.
        Returns:
            True if successfully added.
        """

        async def _action(account_id: str, g_device_id: str):
            # Grab existing data
            bonus_data = await self.slot_res.async_get_active_bonus_info(
                g_device_id, account_id
            )
            current_bonus_mins = 0
            old_override_id = None
            if bonus_data and bonus_data.get("is_active"):
                old_override_id = bonus_data.get("override_id")
                current_bonus_mins = bonus_data.get("remaining_time", [0, 0])[0]

            new_total_minutes = current_bonus_mins + additional_minutes
            await self._async_execute_bonus_set(
                account_id, g_device_id, new_total_minutes
            )
            if old_override_id:
                try:
                    url = (
                        people_url(account_id, f"timeLimitOverride/{old_override_id}")
                        + "?$httpMethod=DELETE"
                    )
                    await self.http_client.async_request("POST", url)
                    _LOGGER.debug("Cleaned up old bonus override %s", old_override_id)
                except NetworkError as err:
                    _LOGGER.warning(
                        "Failed to clean up old bonus %s: %s", old_override_id, err
                    )

        return await self._async_process_devices(
            device_ids,
            "Successfully applied new bonus: %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def async_cancel_time_bonus(self, device_ids: str | list[str]) -> bool:
        """Cancel and revoke any active bonus time for the specified devices.

        Args:
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.

        Returns:
            True if all deletions succeeded (or if no active bonuses existed).
        """

        async def _action(account_id: str, g_device_id: str):
            applied_limits = await self.slot_res.async_get_applied_time_limits(
                account_id
            )
            devices_time_data = applied_limits.get("devices", {})
            device_data = devices_time_data.get(g_device_id, {})
            override_id = device_data.get("bonus_override_id")

            if not override_id:
                _LOGGER.debug(
                    "No active bonus override found for device %s", g_device_id
                )
                return
            validate_id(override_id, "override_id")
            _LOGGER.debug(
                "Cancelling time bonus override %s for account %s",
                override_id,
                account_id,
            )
            # Use POST with $httpMethod=DELETE query parameter (Google API convention)
            # TODO: can this be handelled by params? need to test
            url = (
                people_url(account_id, f"timeLimitOverride/{override_id}")
                + "?$httpMethod=DELETE"
            )
            await self.http_client.async_request("POST", url)

        return await self._async_process_devices(
            device_ids,
            "Successfully cancelled time bonus for %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def async_get_active_bonus_info(
        self, target_device_id: str
    ) -> dict[str, Any] | None:
        """Finds the most recent active bonus time grant for a device from the cache.

        Args:
            target_device_id:  HA device ID.

        Returns:
            A dict containing the 'override_id', 'timestamp_ms', 'bonus_seconds',
            a 'remaining_time' tuple of [mins, secs] (or None), and an 'is_active' bool.
            Returns None if no bonus info is found in the cache.
        """

        account_id, g_device_id = self.extract_ids_from_device(
            self.hass, target_device_id
        )

        return await self.slot_res.async_resolve_active_bonus(account_id, g_device_id)
