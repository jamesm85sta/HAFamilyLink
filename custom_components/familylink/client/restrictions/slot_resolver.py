"""Shared slot cache and protobuf ID resolver for Family Link restrictions."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.utils import (
    parse_device_time_limits,
    parse_schedules,
    people_url,
)
from custom_components.familylink.exceptions import NetworkError

_LOGGER = logging.getLogger(__name__)
if TYPE_CHECKING:
    from ..family_link_http_client import FamilyLinkHTTPClient
    from ..family_manager import FamilyManager


class SlotResolver:
    """Manages weekly schedule caching and slot ID lookups."""

    _WEEKLY_SLOT_CACHE_TTL = 60  # seconds

    def __init__(
        self, http_client: FamilyLinkHTTPClient, family_manager: FamilyManager
    ) -> None:
        self.http_client = http_client
        self.family_manager = family_manager
        # account_id -> (fetched_at, raw timeLimit response)
        self._weekly_slot_cache = APICache(
            http_client=self.http_client,
            params=[
                ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
                ("timeLimitKey.type", "SUPERVISED_DEVICES"),
            ],
            default_ttl=self._WEEKLY_SLOT_CACHE_TTL,
        )

    async def get_daily_limit_uuids(
        self,
        account_id: str,
    ) -> dict[int, str]:
        """Returns a dictionary of daily limit slot UUIDs."""
        raw_data = await self._get_weekly_slot_cache(account_id)

        if not raw_data or not isinstance(raw_data, list):
            return {}

        uuids = {}

        def _search_nested(item: Any):
            if isinstance(item, list):
                # Daily limit shape: [uuid (str, len 36), day (1-7), state_flag (int), minutes (int)]
                if (
                    len(item) >= 4
                    and isinstance(item[0], str)
                    and len(item[0]) == 36
                    and isinstance(item[1], int)
                    and 1 <= item[1] <= 7
                    and isinstance(item[2], int)
                    and isinstance(item[3], int)
                ):
                    uuids[item[1]] = item[0]

                for subitem in item:
                    _search_nested(subitem)

        _search_nested(raw_data)

        _LOGGER.debug("Successfully extracted Daily Limit UUIDs: %s", uuids)

        # Fallback to legacy DAY_CODES if nothing found
        if not uuids:
            from custom_components.familylink.schedules import DAY_CODES

            return DAY_CODES

        return uuids

    async def _get_weekly_slot_cache(self, account_id: str):
        url = people_url(account_id, "timeLimit")
        return await self._weekly_slot_cache.get(url)

    def clear_cache(self, account_id: str) -> None:
        """Forcefully invalidate the weekly slot cache for an account.
        Should be called after every write operation."""
        url = people_url(account_id, "timeLimit")
        self._weekly_slot_cache.clear(url)

    async def async_get_time_limit(
        self, account_id: str | None = None
    ) -> dict[str, Any]:
        """Get time limit rules and schedules (bedtime/schooltime).

        Args:
                account_id: User ID of the supervised child (required)

        Returns:
                Dictionary with:
                - bedtime_enabled: Boolean
                - school_time_enabled: Boolean
                - bedtime_schedule: List of {day, start, end} dicts
                - school_time_schedule: List of {day, start, end} dicts
                - always_allow_downtime: Boolean
                - always_allow_schooltime: Boolean
        """
        if account_id is None:
            _LOGGER.error("no account id provided in get time limits")

        data = await self._get_weekly_slot_cache(account_id)

        if not data or not isinstance(data, list) or len(data) < 2:
            _LOGGER.error("Failed to retrieve or parse time limit data from cache.")
            return {
                "bedtime_enabled": False,
                "school_time_enabled": False,
                "bedtime_enabled_today": None,
                "bedtime_schedule": [],
                "school_time_schedule": [],
                "bedtime_rule_id": None,
                "schooltime_rule_id": None,
            }

        # _LOGGER.debug("Time limit rules response: %s", data)

        # Unwrap the response: [[metadata], [real_data]] -> [real_data]
        if not isinstance(data, list) or len(data) < 2:
            _LOGGER.error("Unexpected response structure: %s", data)
            return {
                "bedtime_enabled": False,
                "school_time_enabled": False,
                "bedtime_enabled_today": None,
                "bedtime_schedule": [],
                "school_time_schedule": [],
                "bedtime_rule_id": None,
                "schooltime_rule_id": None,
            }

        data = data[1]  # Extract the real data array (index 1)
        _LOGGER.debug(
            "Unwrapped data from response_data[1], type: %s, len: %s",
            type(data),
            len(data) if isinstance(data, list) else "N/A",
        )

        return parse_schedules(data)

    async def async_get_applied_time_limits(
        self, account_id: str | None = None
    ) -> dict[str, Any]:
        """Get applied time limits for all devices (time remaining, windows, etc.).

        Args:
                account_id: User ID of the supervised child (optional)

        Returns:
                Dictionary with:
                - device_lock_states: Dict mapping device_id to locked state
                - devices: Dict mapping device_id to device time limit data:
                - total_allowed_minutes: Total allowed today
                - used_minutes: Time used today
                - remaining_minutes: Time remaining
                - daily_limit_enabled: Boolean
                - daily_limit_minutes: Configured daily limit
                - bedtime_window: {start_ms, end_ms} or None
                - schooltime_window: {start_ms, end_ms} or None
                - bedtime_active: Boolean
                - schooltime_active: Boolean
                - bedtime_enabled_today: True if any device has an enabled bedtime
                rule for the current weekday (combines weekly + daily overrides;
                used by the bedtime switch for issue #114).
                - schooltime_enabled_today: same for school time.
        """
        if account_id is None:
            account_id = await self.family_manager.async_get_supervised_child_id()

        url = people_url(account_id, "appliedTimeLimits")
        params = [("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME")]

        try:
            _LOGGER.debug("Fetching applied time limits from %s", url)
            data = await self.http_client.async_request("GET", url, params=params)
        except NetworkError as err:
            _LOGGER.warning("Data retrieval error for %s: %s", url, err)

        _LOGGER.debug(
            "Applied time limits response (first 500 chars): %s",
            str(data)[:500],
        )

        device_lock_states = {}
        devices = {}
        # Today-effective flags computed from the per-device rule entries.
        # Used by the switches to reflect the actual locked/unlocked state on
        # the child device for today (issue #114) — combines weekly policy
        # with any daily override that's been applied. See doc note in
        # GOOGLE_FAMILY_LINK_API_ANALYSIS.md ("appliedTimeLimits effective
        # state for today").
        bedtime_enabled_today = False
        schooltime_enabled_today = False

        if len(data) > 1 and isinstance(data[1], list):
            for device_data in data[1]:
                if not isinstance(device_data, list) or len(device_data) < 25:
                    continue

                # Extract device ID
                device_id = None
                if (
                    device_data[0]
                    and isinstance(device_data[0], list)
                    and len(device_data[0]) > 3
                ):
                    device_id = device_data[0][3]
                elif len(device_data) > 25 and device_data[25]:
                    device_id = device_data[25]

                if not device_id:
                    continue

                # Parse lock state
                has_lock_override = device_data[0] is not None and isinstance(
                    device_data[0], list
                )
                if has_lock_override and len(device_data[0]) > 2:
                    action_code = device_data[0][2]
                    is_locked = action_code == 1
                else:
                    is_locked = False
                device_lock_states[device_id] = is_locked

                device_info = parse_device_time_limits(device_id, device_data)
                if device_info.get("bedtime_enabled_today"):
                    bedtime_enabled_today = True
                if device_info.get("schooltime_enabled_today"):
                    schooltime_enabled_today = True
                # Log final daily_limit values for this device
                _LOGGER.debug(
                    "Device %s: daily_limit_enabled=%s, daily_limit_minutes=%s",
                    device_id,
                    device_info.get("daily_limit_enabled", False),
                    device_info.get("daily_limit_minutes", 0),
                )

                devices[device_id] = device_info
                _LOGGER.debug("Device %s parsed: %s", device_id, device_info)

        return {
            "device_lock_states": device_lock_states,
            "devices": devices,
            # Today-effective flags (issue #114): combine weekly policy
            # with daily overrides so the HA switches show what Google
            # actually applies on the child device right now, instead of
            # only the weekly revision.
            "bedtime_enabled_today": bedtime_enabled_today,
            "schooltime_enabled_today": schooltime_enabled_today,
        }

    async def async_resolve_active_bonus(
        self, account_id: str, device_id: str
    ) -> dict[str, Any] | None:
        """Locate the most recent active bonus time grant for a device from the cache.

        Crawls the raw Google cache payload to isolate the latest Type 10 override
        for the given device token. Calculates the remaining time based on the origin
        timestamp and the device's clock.
        """
        raw_data = await self._get_weekly_slot_cache(account_id)
        if not raw_data or len(raw_data) < 2:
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
                if len(item) >= 4 and item[2] == 10 and item[3] == device_id:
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

        # 3. Extract bonus duration and nanos from the inner payload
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
