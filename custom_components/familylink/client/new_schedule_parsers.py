from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.utils import (
    people_url,
)
from .schedule_data_classes import (
    AppliedTimeLimitsData,
    DeviceLimits,
    DeviceData,
    TimeWindow,
    DailyLimit,
)

_LOGGER = logging.getLogger(__name__)
if TYPE_CHECKING:
    from ..family_link_http_client import FamilyLinkHTTPClient
    from ..family_manager import FamilyManager

DEVICE_IDX_LOCK_STATE = 0
DEVICE_IDX_USED_MIN = 20
DEVICE_IDX_DEVICE_ID = 25

PAYLOAD_IDX_DATA = 1
LOCK_NODE_ACTION_IDX = 2
LOCK_NODE_DEVICE_ID_IDX = 3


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

    async def get_applied_limits(self, account_id: str) -> AppliedTimeLimitsData | None:
        # TODO: consider moving caching to the parsed data.
        if account_id is None:
            _LOGGER.error("You must supply and account id")
            return None
        url = people_url(account_id, "appliedTimeLimits")
        data = await self._applied_time_data_cache.get(url)
        return parse_applied_limits_payload(data)


def parse_applied_limits_payload(raw_data: list) -> AppliedTimeLimitsData:

    parsed = AppliedTimeLimitsData()

    if len(raw_data) > PAYLOAD_IDX_DATA and isinstance(
        raw_data[PAYLOAD_IDX_DATA], list
    ):
        for device_data in raw_data[PAYLOAD_IDX_DATA]:
            if not isinstance(device_data, list) or len(device_data) < 25:
                continue
            # Extract device ID
            new_device = parse_device_time_limits(device_data)
            if new_device:
                parsed.devices.append(new_device)

    return parsed


def parse_device_time_limits(device_data: list) -> DeviceData | None:
    if not device_data:
        return None

    device = DeviceData()

    # 1. Grab Lock / Bonus state
    if (
        device_data[DEVICE_IDX_LOCK_STATE] is not None
        and isinstance(device_data[DEVICE_IDX_LOCK_STATE], list)
        and len(device_data[DEVICE_IDX_LOCK_STATE]) > 2
    ):
        action_code = device_data[DEVICE_IDX_LOCK_STATE][LOCK_NODE_ACTION_IDX]
        if action_code == 1:
            device.is_locked = True
        elif action_code == 10:
            device.bonus_seconds = _extract_bonus_time(
                device_data[DEVICE_IDX_LOCK_STATE]
            )
        else:
            _LOGGER.debug("Unkown action code found in parse_device_time_limits.")
    # 2. Extract Device ID (using your existing helper)
    device.device_id = _extract_device_id(device_data)

    # 3. Extract Used Minutes
    if (
        len(device_data) > DEVICE_IDX_USED_MIN
        and isinstance(device_data[DEVICE_IDX_USED_MIN], str)
        and device_data[DEVICE_IDX_USED_MIN].isdigit()
    ):
        device.used_msec = int(device_data[DEVICE_IDX_USED_MIN])

    # 4. Hunt for all Daily Limits using the predicate
    for item in extract_nodes(device_data, is_daily_limit):
        device.daily_limits.append(
            DailyLimit(day=item[1], enabled=(item[2] == 2), minutes=item[3])
        )

    # 5. Hunt for all Time Windows using the predicate
    for item in extract_nodes(device_data, is_time_window):
        parent_rule = item[7] if isinstance(item[7], str) else None
        device.time_windows.append(
            TimeWindow(
                day=item[1],
                enabled=(item[2] == 2),
                start=item[3],
                end=item[4],
                slot_id=item[0],
                parent_rule_id=parent_rule,
            )
        )
    return device


def _extract_device_id(device_data):
    device_id = None
    if len(device_data) > DEVICE_IDX_DEVICE_ID and isinstance(
        device_data[DEVICE_IDX_DEVICE_ID], str
    ):
        device_id = device_data[DEVICE_IDX_DEVICE_ID]
    # Fallback: Position 0 contains the override/lock block which mirrors
    # the ID
    elif (
        len(device_data) > 0
        and isinstance(device_data[DEVICE_IDX_LOCK_STATE], list)
        and len(device_data[DEVICE_IDX_LOCK_STATE]) > LOCK_NODE_DEVICE_ID_IDX
        and isinstance(device_data[DEVICE_IDX_LOCK_STATE][LOCK_NODE_DEVICE_ID_IDX], str)
    ):
        device_id = device_data[DEVICE_IDX_LOCK_STATE][LOCK_NODE_DEVICE_ID_IDX]
    if not device_id:
        _LOGGER.debug("Could not extract device ID from payload block. Skipping.")
        return None
    return device_id


def _extract_bonus_time(lock_data: list) -> int:
    """Safely extracts bonus override ID and duration in minutes."""
    if not lock_data or len(lock_data) <= 13:
        return 0
    # Safely extract the deeply nested bonus seconds
    try:
        bonus_seconds_str = lock_data[13][0][0]
        if isinstance(bonus_seconds_str, str) and bonus_seconds_str.isdigit():
            return int(bonus_seconds_str)
    except (IndexError, TypeError, ValueError):
        _LOGGER.debug("error attempting to extract the bonus seconds/")
    return 0


def extract_nodes(data: Any, predicate: callable) -> list[Any]:
    """
    Recursively walk the Google payload and return all lists that match the predicate.
    """
    results = []
    if isinstance(data, list):
        if predicate(data):
            results.append(data)
        for item in data:
            results.extend(extract_nodes(item, predicate))
    return results


def is_daily_limit(item: Any) -> bool:
    """Matches a 6-element list containing day, state, and minutes."""
    return (
        isinstance(item, list)
        and len(item) == 6
        and isinstance(item[0], str)
        and len(item[0]) == 36  # UUID
        and isinstance(item[1], int)  # Day
        and isinstance(item[2], int)  # State Flag
        and isinstance(item[3], int)  # Minutes
    )


def is_time_window(item: Any) -> bool:
    """Matches an 8-element list containing day, state, and start/end times."""
    return (
        isinstance(item, list)
        and len(item) == 8
        and isinstance(item[0], str)
        and isinstance(item[1], int)  # Day
        and isinstance(item[2], int)  # State Flag
        and isinstance(item[3], list)
        and len(item[3]) == 2  # Start [H, M]
        and isinstance(item[4], list)
        and len(item[4]) == 2  # End [H, M]
    )
