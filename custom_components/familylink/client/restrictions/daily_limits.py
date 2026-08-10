import json
import logging
from typing import TYPE_CHECKING, Any
import time
import asyncio
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from custom_components.familylink.exceptions import NetworkError

from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.schedules import (
    DAY_CODES,
)

from ..utils import (
    people_url,
    validate_id,
    extract_ids_from_device,
    async_resolve_account_ids,
    async_resolve_device_ids,
)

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
        self.family_manager = family_manager
        self.slot_resolver = slot_resolver
        self.HTTPclient = http_client

    async def async_enable_daily_limit(self, device_ids: str | list[str]) -> bool:
        """Enable the standard daily time limit policy.

        Args:
            device_ids: A Home Assistant device ID, a comma-separated string of IDs,
                a list of IDs, or the keyword 'all' to apply to all supervised children.

        Returns:
            True if the request was successful for all targeted accounts, False otherwise.
        """
        account_iterator = await async_resolve_account_ids(
            self.hass, self.family_manager, device_ids
        )
        is_success = True
        for i, account_id in enumerate(account_iterator):
            url = people_url(account_id, "timeLimit:update")
            # Payload format: [null, account_id, [null, [[2, null, null, null]]], null, [1]]
            # Status 2 = enabled
            payload = json.dumps(
                [None, account_id, [None, [[2, None, None, None]]], None, [1]]
            )
            try:
                await self.HTTPclient.async_request(
                    "POST", url, data=payload, params={"$httpMethod": "PUT"}
                )

            except NetworkError as err:
                _LOGGER.error(
                    "Failed to enable time limits for account_id %s: %s",
                    account_id,
                    err,
                )
                is_success = False
            self.slot_resolver._clear_cache(account_id)

            if i != len(account_iterator) - 1:
                await asyncio.sleep(0.1)  # prevent spamming the endpoint
        if is_success:
            _LOGGER.info("Successfully enabled daily limit for devices: %s", device_ids)
        return is_success

    async def async_disable_daily_limit(self, device_ids: str | list[str]) -> bool:
        """Disable the standard daily time limit policy.

        Args:
            device_ids: A Home Assistant device ID, a comma-separated string of IDs,
                a list of IDs, or the keyword 'all' to apply to all supervised children.

        Returns:
            True if the request was successful for all targeted accounts, False otherwise.
        """
        account_iterator = await async_resolve_account_ids(
            self.hass, self.family_manager, device_ids
        )
        is_success = True
        for i, account_id in enumerate(account_iterator):
            url = people_url(account_id, "timeLimit:update")
            # Payload format: [null, account_id, [null, [[1, null, null, null]]], null, [1]]
            # Status 1 = disabled
            payload = json.dumps(
                [None, account_id, [None, [[1, None, None, None]]], None, [1]]
            )
            try:
                await self.HTTPclient.async_request(
                    "POST", url, data=payload, params={"$httpMethod": "PUT"}
                )

            except NetworkError as err:
                _LOGGER.error(
                    "Failed to disable time limits for account_id %s: %s",
                    account_id,
                    err,
                )
                is_success = False
            self.slot_resolver._clear_cache(account_id)

            if i != len(account_iterator) - 1:
                await asyncio.sleep(0.1)  # prevent spamming the endpoint
        if is_success:
            _LOGGER.info(
                "Successfully disabled daily limit for devices: %s", device_ids
            )
        return is_success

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
        device_iterator = await async_resolve_device_ids(
            self.hass, self.family_manager, device_ids
        )
        success = True
        for i, device in enumerate(device_iterator):
            account_id, g_device_id = device[0], device[1]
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
                            g_device_id,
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
                g_device_id,
            )
            try:
                await self.HTTPclient.async_request("POST", url, data=payload)
            except NetworkError as err:
                _LOGGER.error(
                    "Failed to set today's daily limit for device %s: %s",
                    g_device_id,
                    err,
                )
                success = False
            if i != len(device_iterator) - 1:
                await asyncio.sleep(0.1)  # prevent spamming the endpoint
            self.slot_resolver._clear_cache(account_id)
        if success:
            _LOGGER.info("Successfully applied daily limit for today: %s", device_ids)

        return success

    async def async_set_weekly_daily_limit(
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
        account_iterator = await async_resolve_account_ids(
            self.hass, self.family_manager, device_ids
        )
        is_success = True
        for i, account_id in enumerate(account_iterator):
            url = people_url(account_id, "timeLimit:update")

            day_uuids = await self.slot_resolver.get_daily_limit_uuids(account_id)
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
                "Updating weekly daily limits for %s days %s to %s mins (Enabled: %s)",
                account_id,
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
                _LOGGER.warning("Setting daily limits failed: %s", err)
                is_success = False
            if i != len(account_iterator) - 1:
                await asyncio.sleep(0.1)  # prevent spamming the endpoint
            self.slot_resolver._clear_cache(account_id)

        if is_success:
            _LOGGER.info("Successfully set new daily limit data")
        return True

    async def _async_execute_bonus_set(
        self, account_id: str, g_device_id: str, total_bonus_minutes: int
    ) -> None:
        """Internal helper: Executes a Type 10 Bonus request and invalidates cache."""
        bonus_seconds = total_bonus_minutes * 60
        payload = json.dumps(
            [
                None,
                account_id,
                [
                    [
                        None,
                        None,
                        10,
                        g_device_id,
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
        await self.HTTPclient.async_request("POST", url, data=payload)
        self.slot_resolver._clear_cache(account_id)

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
        device_iterator = await async_resolve_device_ids(
            self.hass, self.family_manager, device_ids
        )
        success = True

        for index, device in enumerate(device_iterator):
            account_id, g_device_id = device[0], device[1]

            # Grab existing data
            old_override_id = None
            bonus_data = await self.async_get_active_bonus_info(g_device_id, account_id)
            if bonus_data and bonus_data.get("is_active"):
                old_override_id = bonus_data.get("override_id")

            try:
                await self._async_execute_bonus_set(
                    account_id, g_device_id, total_bonus_minutes
                )
            except NetworkError as err:
                _LOGGER.warning("Set bonus time failed for %s: %s", g_device_id, err)
                success = False
            if success and old_override_id:
                try:
                    url = (
                        people_url(account_id, f"timeLimitOverride/{old_override_id}")
                        + "?$httpMethod=DELETE"
                    )
                    await self.HTTPclient.async_request("POST", url)
                    _LOGGER.debug("Cleaned up old bonus override %s", old_override_id)
                except NetworkError as err:
                    _LOGGER.warning(
                        "Failed to clean up old bonus %s: %s", old_override_id, err
                    )

            if index < len(device_iterator) - 1:
                await asyncio.sleep(0.1)
        if success:
            _LOGGER.info("Successfully applied bonus time to: %s", device_ids)
        return success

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
        device_iterator = await async_resolve_device_ids(
            self.hass, self.family_manager, device_ids
        )
        success = True

        for index, device in enumerate(device_iterator):
            account_id, g_device_id = device[0], device[1]

            # Grab existing data
            bonus_data = await self.async_get_active_bonus_info(g_device_id, account_id)
            current_bonus_mins = 0
            old_override_id = None
            if bonus_data and bonus_data.get("is_active"):
                old_override_id = bonus_data.get("override_id")
                current_bonus_mins = bonus_data.get("remaining_time", [0, 0])[0]

            new_total_minutes = current_bonus_mins + additional_minutes

            try:
                await self._async_execute_bonus_set(
                    account_id, g_device_id, new_total_minutes
                )
            except NetworkError as err:
                _LOGGER.error(
                    "Failed to add bonus time for device %s: %s", g_device_id, err
                )
                success = False

            if success and old_override_id:
                try:
                    url = (
                        people_url(account_id, f"timeLimitOverride/{old_override_id}")
                        + "?$httpMethod=DELETE"
                    )
                    await self.HTTPclient.async_request("POST", url)
                    _LOGGER.debug("Cleaned up old bonus override %s", old_override_id)
                except NetworkError as err:
                    _LOGGER.warning(
                        "Failed to clean up old bonus %s: %s", old_override_id, err
                    )

            if index < len(device_iterator) - 1:
                await asyncio.sleep(0.1)
        if success:
            _LOGGER.info("Successfully applied extra bonus time to: %s", device_ids)
        return success

    async def async_cancel_time_bonus(self, device_ids: str | list[str]) -> bool:
        """Cancel and revoke any active bonus time for the specified devices.

        Args:
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.

        Returns:
            True if all deletions succeeded (or if no active bonuses existed).
        """
        device_iterator = await async_resolve_device_ids(
            self.hass, self.family_manager, device_ids
        )
        success = True
        for i, device in enumerate(device_iterator):
            account_id, g_device_id = device[0], device[1]
            applied_limits = await self.slot_resolver.async_get_applied_time_limits(
                account_id
            )
            devices_time_data = applied_limits.get("devices", {})
            device_data = devices_time_data.get(g_device_id, {})
            override_id = device_data.get("bonus_override_id")

            if not override_id:
                _LOGGER.debug(
                    "No active bonus override found for device %s", g_device_id
                )
                continue
            validate_id(override_id, "override_id")
            _LOGGER.debug(
                "Cancelling time bonus override %s for account %s",
                override_id,
                account_id,
            )
            try:
                # Use POST with $httpMethod=DELETE query parameter (Google API convention)
                url = (
                    people_url(account_id, f"timeLimitOverride/{override_id}")
                    + "?$httpMethod=DELETE"
                )
                await self.HTTPclient.async_request("POST", url)
            except NetworkError as err:
                _LOGGER.error(
                    "Failed to delete bonus time for device %s: %s", g_device_id, err
                )
                success = False
            self.slot_resolver._clear_cache(account_id)
            if i != len(device_iterator) - 1:
                await asyncio.sleep(0.1)  # prevent spamming the endpoint

        if success:
            _LOGGER.info("Successfully cancelled time bonus for %s", device_ids)

        return success

    async def async_get_active_bonus_info(
        self, target_device_id: str, target_child_id: str | None
    ) -> dict[str, Any] | None:
        """Locate the most recent active bonus time grant for a device from the cache.

        Crawls the raw Google cache payload to isolate the latest Type 10 override
        for the given device token. Calculates the remaining time based on the origin
        timestamp and the device's clock.

        Args:
            target_device_id: The Google device token string (or HA entity ID).
            target_child_id: The Google account ID of the child.

        Returns:
            A dict containing the 'override_id', 'timestamp_ms', 'bonus_seconds',
            a 'remaining_time' tuple of [mins, secs] (or None), and an 'is_active' bool.
            Returns None if no bonus info is found in the cache.
        """
        if not target_child_id:
            account_id, g_device_id = extract_ids_from_device(
                self.hass, target_device_id
            )
        else:
            account_id = target_child_id
            g_device_id = target_device_id

        raw_data = await self.slot_resolver._get_weekly_slot_cache(account_id)
        if not raw_data:
            return None

        data = raw_data[1]

        most_recent_item = []
        highest_epoch = -1

        # 1. Recursively hunt for Type 10 overrides matching the device ID
        def _search(item):
            nonlocal most_recent_item, highest_epoch
            if isinstance(item, list):
                # Type 10 = Bonus Time override
                # item[3] is the device_id, item[1] is the millisecond epoch timestamp
                if len(item) >= 4 and item[2] == 10 and item[3] == g_device_id:
                    try:
                        epoch_val = int(item[1])
                        if epoch_val > highest_epoch:
                            highest_epoch = epoch_val
                            most_recent_item = item
                    except (ValueError, TypeError):
                        pass
                for subitem in item:
                    _search(subitem)

        _search(data)

        if not most_recent_item:
            return None

        # 2. Extract timestamp and calculate applied epoch seconds
        timestamp_ms_str = most_recent_item[1]
        applied_epoch_sec = int(timestamp_ms_str) / 1000.0

        # 3. Extract bonus duration and nanos from the inner payload (e.g., [['869', 842000000]] or [['300']])
        bonus_payload = most_recent_item[-1]
        bonus_seconds = 0.0
        nanos = 0

        try:
            if isinstance(bonus_payload, list) and len(bonus_payload) > 0:
                inner = bonus_payload[0]
                if isinstance(inner, list) and len(inner) > 0:
                    bonus_seconds = float(inner[0])
                    if len(inner) > 1 and inner[1] is not None:
                        nanos = int(inner[1])
                        bonus_seconds += nanos / 1_000_000_000
        except (ValueError, TypeError):
            pass

        # 4. Calculate expiration and active state
        now = time.time()
        expiration_epoch_sec = applied_epoch_sec + bonus_seconds
        is_active = now < expiration_epoch_sec

        # 5. Compute remaining time tuple [mins, seconds] if active, else None
        if is_active:
            remaining_sec = expiration_epoch_sec - now
            mins = int(remaining_sec // 60)
            secs = int(remaining_sec % 60)
            remaining_time = [mins, secs]
        else:
            remaining_time = None

        return {
            "override_id": most_recent_item[0],
            "timestamp_ms": timestamp_ms_str,
            "bonus_seconds": bonus_seconds,
            "nanos": nanos,
            "remaining_time": remaining_time,
            "is_active": is_active,
        }
