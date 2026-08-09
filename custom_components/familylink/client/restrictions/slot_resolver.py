"""Shared slot cache and protobuf ID resolver for Family Link restrictions."""

from __future__ import annotations
from homeassistant.util import dt as dt_util

import logging
import time
from typing import TYPE_CHECKING, Any
from custom_components.familylink.exceptions import NetworkError
from custom_components.familylink.client.utils import (
    parse_device_time_limits,
    parse_schedules,
    people_url,
)

_LOGGER = logging.getLogger(__name__)
if TYPE_CHECKING:
    from ..FamilyLinkHTTPClient import FamilyLinkHTTPClient
    from ..FamilyManager import FamilyManager

from custom_components.familylink.schedules import (
    DAY_CODES,
)


class SlotResolver:
    # Day-of-week → day_code used by Google's batchCreate payloads (bedtime
    # overrides, daily limit overrides). ISO weekday: 1=Monday … 7=Sunday.
    # Defined in schedules.py; aliased here so the existing self._DAY_CODES
    # call sites keep working without a second copy of the table.
    _DAY_CODES = DAY_CODES

    """Manages weekly schedule caching and slot ID lookups."""

    _WEEKLY_SLOT_CACHE_TTL = 60  # seconds

    def __init__(
        self, http_client: FamilyLinkHTTPClient, family_manager: FamilyManager
    ) -> None:
        self.family_manager = family_manager
        # account_id -> (fetched_at, raw timeLimit response)
        self._weekly_slot_cache: dict[str, tuple[float, Any]] = {}
        self.HTTPclient = http_client

    # Slot-id protobuf field 1 ("rule type"): 1 = bedtime, 3 = school time.
    _SLOT_TYPE_BEDTIME = 1

    async def _get_weekly_slot_cache(self, account_id: str):
        now = time.time()
        cached = self._weekly_slot_cache.get(account_id)
        if cached and now - cached[0] < self._WEEKLY_SLOT_CACHE_TTL:
            return cached[1]
        try:
            get_url = people_url(account_id, "timeLimit")
            params = [
                ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
                ("timeLimitKey.type", "SUPERVISED_DEVICES"),
            ]
            data = await self.HTTPclient.async_request("GET", get_url, params=params)
            self._weekly_slot_cache[account_id] = (now, data)
            return data

        except NetworkError as err:
            _LOGGER.error("Weekly bedtime slot lookup failed (network error): %s", err)
            return None

    async def async_get_time_limit(
        self, account_id: str | None = None
    ) -> dict[str, Any]:
        """Get time limit rules and schedules (bedtime/schooltime).

        Args:
                account_id: User ID of the supervised child (optional)

        Returns:
                Dictionary with:
                - bedtime_enabled: Boolean
                - school_time_enabled: Boolean
                - bedtime_schedule: List of {day, start, end} dicts
                - school_time_schedule: List of {day, start, end} dicts
        """
        if account_id is None:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "timeLimit")

        try:
            params = [
                ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
                ("timeLimitKey.type", "SUPERVISED_DEVICES"),
            ]

            _LOGGER.debug("Fetching time limit rules from %s", url)
            data = await self.HTTPclient.async_request("GET", url, params=params)
        except NetworkError:
            return {
                "bedtime_enabled": False,
                "school_time_enabled": False,
                "bedtime_enabled_today": None,
                "bedtime_schedule": [],
                "school_time_schedule": [],
                "bedtime_rule_id": None,
                "schooltime_rule_id": None,
            }

        _LOGGER.debug("Time limit rules response: %s", data)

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

        today_day_code = self._DAY_CODES.get(dt_util.now().isoweekday())

        return parse_schedules(data, today_day_code)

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

        _LOGGER.debug("Fetching applied time limits from %s", url)
        data = await self.HTTPclient.async_request("GET", url, params=params)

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
