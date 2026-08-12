"""Shared slot cache and protobuf ID resolver for Family Link restrictions."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any
from homeassistant.util import dt as dt_util

from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.utils import (
    parse_device_time_limits,
    parse_schedules,
    people_url,
    _extract_revisions,
)

_LOGGER = logging.getLogger(__name__)
if TYPE_CHECKING:
    from ..family_link_http_client import FamilyLinkHTTPClient
    from ..family_manager import FamilyManager


class SlotResolver:
    """Manages weekly schedule caching and slot ID lookups."""

    _WEEKLY_SLOT_CACHE_TTL = 60  # seconds
    _ACTIVE_CACHE_TTL = 60

    def __init__(
        self, http_client: FamilyLinkHTTPClient, family_manager: FamilyManager
    ) -> None:
        self.http_client = http_client
        self.family_manager = family_manager
        self._weekly_slot_cache = APICache(
            http_client=self.http_client,
            params=[
                ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
                ("timeLimitKey.type", "SUPERVISED_DEVICES"),
            ],
            default_ttl=self._WEEKLY_SLOT_CACHE_TTL,
        )

        self._applied_time_data_cache = APICache(
            self.http_client,
            params=[("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME")],
            default_ttl=self._WEEKLY_SLOT_CACHE_TTL,
        )

    async def get_schooltime_slot_ids(self, account_id: str) -> dict[int, list[str]]:
        """Returns a dictionary mapping days (1-7) to a list of School Time slot IDs."""
        raw_data = await self._get_weekly_slot_cache(account_id)

        if not raw_data or not isinstance(raw_data, list):
            return {}

        slot_ids: dict[int, list[str]] = {}

        def _search_nested(item: Any):
            if isinstance(item, list):
                if (
                    len(item) >= 5
                    and isinstance(item[0], str)
                    and item[0].startswith("CAMQ")
                    and isinstance(item[1], int)
                    and 1 <= item[1] <= 7
                    and isinstance(
                        item[3], list
                    )  # Ensure it has the [h, m] schedule list
                ):
                    day = item[1]
                    slot_id = item[0]

                    if day not in slot_ids:
                        slot_ids[day] = []
                    if slot_id not in slot_ids[day]:
                        slot_ids[day].append(slot_id)

                for subitem in item:
                    _search_nested(subitem)

        _search_nested(raw_data)

        _LOGGER.debug("Successfully extracted School Time IDs: %s", slot_ids)
        return slot_ids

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

    async def _get_applied_time_limits_cache(self, account_id: str):
        url = people_url(account_id, "appliedTimeLimits")
        return await self._applied_time_data_cache.get(url)

    async def _get_weekly_slot_cache(self, account_id: str):
        url = people_url(account_id, "timeLimit")
        return await self._weekly_slot_cache.get(url)

    def clear_cache(self, account_id: str) -> None:
        """Forcefully invalidate the weekly slot cache for an account.
        Should be called after every write operation."""
        url = people_url(account_id, "timeLimit")
        self._weekly_slot_cache.clear(url)
        url = people_url(account_id, "appliedTimeLimits")
        self._applied_time_data_cache.clear()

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
        """
        if account_id is None:
            account_id = await self.family_manager.async_get_supervised_child_id()

        data = await self._get_applied_time_limits_cache(account_id)
        _LOGGER.debug(
            "Applied time limits response : %s",  # (first 500 chars)
            str(data),  # [:500],
        )
        devices = {}
        bedtime_enabled_today = False
        schooltime_enabled_today = False

        if len(data) > 1 and isinstance(data[1], list):
            for device_data in data[1]:
                if not isinstance(device_data, list) or len(device_data) < 25:
                    continue
                # Extract device ID
                if len(device_data) > 25 and isinstance(device_data[25], str):
                    device_id = device_data[25]
                # Fallback: Position 0 contains the override/lock block which mirrors
                # the ID hopefully never needed
                elif (
                    len(device_data) > 0
                    and isinstance(device_data[0], list)
                    and len(device_data[0]) > 3
                    and isinstance(device_data[0][3], str)
                ):
                    device_id = device_data[0][3]

                if not device_id:
                    _LOGGER.debug(
                        "Could not extract device ID from payload block. Skipping."
                    )
                    continue

                devices[device_id] = parse_device_time_limits(device_data)

                if devices[device_id].get("bedtime_enabled_today"):
                    bedtime_enabled_today = True
                if devices[device_id].get("schooltime_enabled_today"):
                    schooltime_enabled_today = True
                # Log final daily_limit values for this device
                _LOGGER.debug(
                    "Device %s: daily_limit_enabled=%s, daily_limit_minutes=%s",
                    device_id,
                    devices[device_id].get("daily_limit_enabled", False),
                    devices[device_id].get("daily_limit_minutes", 0),
                )

                _LOGGER.debug("Device %s parsed: %s", device_id, devices[device_id])

        return {
            "devices": devices,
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

    async def async_resolve_school_time_override(
        self,
        account_id: str,
    ) -> dict[str, Any] | None:
        """Locate the most recent Type 9 school time override for a specific rule UUID."""

        raw_data = await self._get_weekly_slot_cache(account_id)
        if not raw_data or len(raw_data) < 2:
            return None
        data = raw_data[1]

        (_, _, _, schooltime_rule_id) = _extract_revisions(data)
        rule_uuid = schooltime_rule_id
        most_recent_item = None
        highest_epoch = -1

        def _search(item):
            nonlocal most_recent_item, highest_epoch
            if isinstance(item, list):
                # Type 9 = Schedule override (Bedtime or School time)
                if len(item) >= 3 and item[2] == 9:
                    try:
                        epoch_val = int(item[1])

                        matches_rule = False
                        matched_weekday = None

                        # Helper to recursively look for the [weekday, rule_uuid] reference tuple
                        def _contains_rule_school(sub):
                            nonlocal matches_rule, matched_weekday
                            if isinstance(sub, list):
                                if (
                                    len(sub) == 2
                                    and isinstance(sub[0], int)
                                    and 1 <= sub[0] <= 7
                                    and isinstance(sub[1], str)
                                    and rule_uuid in sub[1]
                                ):
                                    matches_rule = True
                                    matched_weekday = sub[0]
                                else:
                                    for elem in sub:
                                        if isinstance(elem, str) and rule_uuid in elem:
                                            matches_rule = True
                                        _contains_rule_school(elem)

                        _contains_rule_school(item)

                        if matches_rule:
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

        return {
            "override_id": most_recent_item[0],
        }
