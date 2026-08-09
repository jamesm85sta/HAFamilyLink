import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from custom_components.familylink.exceptions import NetworkError

from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.schedules import (
    DAY_CODES,
)

from ..utils import people_url, validate_id, extract_ids_from_device

_LOGGER = logging.getLogger(LOGGER_NAME)

if TYPE_CHECKING:
    from ..FamilyLinkHTTPClient import FamilyLinkHTTPClient
    from ..FamilyManager import FamilyManager
    from .slot_resolver import SlotResolver


class DailyLimitManager:
    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        http_client: FamilyLinkHTTPClient,
        family_manager: FamilyManager,
        slot_resolver: SlotResolver,
    ):
        self.hass = hass
        self.config = config
        self._focus_timers = family_manager
        self._focus_timers: dict[str, Any] = {}

        self.family_manager = family_manager
        self.slot_resolver = slot_resolver
        self.HTTPclient = http_client

    async def async_enable_daily_limit(self, account_id: str | None = None) -> bool:
        """Enable daily time limit for a child.

        Args:
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "timeLimit:update")

        # Payload format: [null, account_id, [null, [[2, null, null, null]]], null, [1]]
        # Status 2 = enabled
        payload = json.dumps(
            [None, account_id, [None, [[2, None, None, None]]], None, [1]]
        )
        _LOGGER.debug("Enabling daily limit for account %s", account_id)

        try:
            await self.HTTPclient.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )
        except NetworkError as err:
            _LOGGER.error("enable time limits failed")
        _LOGGER.info("Successfully enabled daily limit for account %s", account_id)
        return True

    async def async_disable_daily_limit(self, account_id: str | None = None) -> bool:
        """Disable daily time limit for a child.

        Args:
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "timeLimit:update")

        # Payload format: [null, account_id, [null, [[1, null, null, null]]], null, [1]]
        # Status 1 = disabled
        payload = json.dumps(
            [None, account_id, [None, [[1, None, None, None]]], None, [1]]
        )

        _LOGGER.debug("Disabling daily limit for account %s", account_id)
        try:
            await self.HTTPclient.async_request(
                "PUT", url, data=payload, params={"$httpMethod": "PUT"}
            )
        except NetworkError as err:
            _LOGGER.error("disable time limits failed")
        _LOGGER.info("Successfully disabled daily limit for account %s", account_id)
        return True

    async def async_set_today_daily_limit_override(
        self,
        enabled: bool,
        device_id: str,
        minutes: int = 0,
        account_id: str | None = None,
    ) -> bool:
        """Create a 'Today Only' override for a specific device's daily limit."""
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        url = people_url(account_id, "timeLimitOverrides:batchCreate")

        current_day = dt_util.now().isoweekday()
        day_uuids = await self.slot_resolver.get_daily_limit_uuids(account_id)
        slot_id = day_uuids.get(current_day)

        state_flag = 2 if enabled else 1

        payload = json.dumps(
            [
                None,
                account_id,
                [
                    [
                        None,
                        None,
                        8,
                        device_id,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        [state_flag, minutes, slot_id],
                    ]
                ],
                [1],
            ]
        )

        _LOGGER.debug(
            "Setting today's daily limit override to %s mins (Enabled: %s) for device %s",
            minutes,
            enabled,
            device_id,
        )
        try:
            await self.HTTPclient.async_request("POST", url, data=payload)
        except NetworkError as err:
            _LOGGER.error("set today daily limit failed")
        return True

    async def async_set_weekly_daily_limit(
        self,
        days: list[int],
        enabled: bool,
        minutes: int | None = None,
        account_id: str | None = None,
    ) -> bool:
        """Update the permanent weekly policy for daily limits on the child's account."""
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        url = people_url(account_id, "timeLimit:update")

        day_uuids = await self.slot_resolver.get_daily_limit_uuids(account_id)
        _LOGGER.debug(day_uuids)
        state_flag = 2 if enabled else 1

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
            "Updating weekly daily limits for days %s to %s mins (Enabled: %s)",
            days,
            minutes,
            enabled,
        )
        try:
            # Note: the weekly update endpoint requires the PUT method override parameter
            await self.HTTPclient.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )
        except NetworkError as err:
            _LOGGER.error("Setting daily limits failed: %s", err)

        return True

    async def async_add_time_bonus(
        self, bonus_minutes: int, device_id: str, account_id: str | None = None
    ) -> bool:
        """Add a time bonus to a device (e.g., 30 minutes extra screen time).

        Args:
                bonus_minutes: Number of minutes to add (e.g., 30 for 30 minutes)
                device_id: Device ID (device token)
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """

        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        # Convert minutes to seconds
        bonus_seconds = bonus_minutes * 60

        # Payload format: [null, account_id, [[null, null, 10, device_token, null, null, null, null, null, null, null, null, null, [[bonus_seconds, 0]]]], [1]]
        payload = json.dumps(
            [
                None,
                account_id,
                [
                    [
                        None,
                        None,
                        10,
                        device_id,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        [[str(bonus_seconds), 0]],
                    ]
                ],
                [1],
            ]
        )
        url = people_url(account_id, "timeLimitOverrides:batchCreate")
        _LOGGER.debug(
            "Adding %s minutes time bonus to device %s",
            bonus_minutes,
            device_id,
        )

        await self.HTTPclient.async_request("POST", url, data=payload)
        _LOGGER.info(
            "Successfully added %s minutes time bonus to device %s",
            bonus_minutes,
            device_id,
        )
        return True

    async def async_cancel_time_bonus(self, device_id: str) -> bool:
        """Cancel an active time bonus override.

        Args:
                override_id: The UUID of the time limit override to cancel
                account_id: id of the device in hass

        Returns:
                True if successful, False otherwise
        """
        account_id, g_device_id = extract_ids_from_device(self.hass, device_id)
        if not account_id:
            _LOGGER.error("Could not resolve account_id for device %s", device_id)
            return False

        applied_limits = await self.slot_resolver.async_get_applied_time_limits(
            account_id
        )
        devices_time_data = applied_limits.get("devices", {})

        device_data = devices_time_data.get(g_device_id, {})
        override_id = device_data.get("bonus_override_id")

        if not override_id:
            _LOGGER.warning("No active bonus override found for device %s", device_id)
            return False
        validate_id(override_id, "override_id")

        # Use POST with $httpMethod=DELETE query parameter (Google API convention)
        url = (
            people_url(account_id, f"timeLimitOverride/{override_id}")
            + "?$httpMethod=DELETE"
        )
        _LOGGER.debug(
            "Cancelling time bonus override %s for account %s",
            override_id,
            account_id,
        )

        await self.HTTPclient.async_request("POST", url)
        _LOGGER.info("Successfully cancelled time bonus for %s", device_id)
        return True
