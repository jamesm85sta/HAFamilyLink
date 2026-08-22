"""
Pure parsing layer for Google Family Link time limits and schedules.

This module extracts structured data from the chaotic, deeply-nested JSON
payloads returned by Google's `timeLimit` and `appliedTimeLimits` endpoints.
Instead of relying on hardcoded array indices, it uses order-agnostic,
shape-hunting predicates to recursively find and extract data nodes into
safely-typed Python dataclasses.
"""

from __future__ import annotations

import logging
from datetime import time
from typing import Any

from .api_cache import APICache
from .const import (
    APPLIED_LIMITS_CACHE_TTL,
    DEVICE_IDX_DEVICE_ID,
    DEVICE_IDX_LOCK_STATE,
    DEVICE_IDX_USED_MIN,
    KNOWN_OVERRIDES,
    LOCK_NODE_ACTION_IDX,
    LOCK_NODE_DEVICE_ID_IDX,
    OVERRIDE_TYPE_BONUSTIME,
    OVERRIDE_TYPE_DAILYLIMIT,
    OVERRIDE_TYPE_LOCK,
    OVERRIDE_TYPE_LOCKLATER,
    OVERRIDE_TYPE_SCHEDULE,
    PAYLOAD_IDX_BONUS_TIME,
    PAYLOAD_IDX_DATA,
    STATE_OFF,
    STATE_ON,
    TOGGLE_ALWAYS_ALLOW_DOWNTIME,
    TOGGLE_ALWAYS_ALLOW_SCHOOLTIME,
    TYPE_BEDTIME,
    TYPE_SCHOOLTIME,
    UUID_LENGTH,
    WEEKLY_SCHEDULE_CACHE_TTL,
)
from .models import HTTPClientProtocol
from .schedule_data_classes import (
    AppliedTimeLimitsData,
    DailyLimit,
    DeviceData,
    OverrideEvent,
    TimeLimitData,
    TimeWindow,
)
from .utils import (
    people_url,
)

_LOGGER = logging.getLogger(__name__)


class TimeDataParser:
    """
    Manages the retrieval and caching of Family Link schedule and time limit data.

    Acts as the bridge between the HTTP client and the pure parsers. By injecting
    the parsers directly into the APICache, raw payloads are parsed exactly once
    upon retrieval, ensuring fast, memory-efficient access to the structured
    dataclasses for subsequent calls.
    """

    def __init__(
        self,
        http_client: HTTPClientProtocol,
    ) -> None:
        self.http_client = http_client
        self._weekly_slot_cache = APICache(
            http_client=self.http_client,
            params=[
                ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
                ("timeLimitKey.type", "SUPERVISED_DEVICES"),
            ],
            default_ttl=WEEKLY_SCHEDULE_CACHE_TTL,
            parser=parse_time_limits_payload,
        )
        self._applied_time_data_cache = APICache(
            self.http_client,
            params=[("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME")],
            default_ttl=APPLIED_LIMITS_CACHE_TTL,
            parser=parse_applied_limits_payload,
        )

    async def get_applied_limits(self, account_id: str) -> AppliedTimeLimitsData | None:
        """
        Fetches and parses the applied time limits for a given account.

        This includes device-specific data such as current lock state, active
        bonus time, and minutes used today.
        """
        if account_id is None:
            _LOGGER.error("You must supply and account id")
            return None
        url = people_url(account_id, "appliedTimeLimits")
        data = await self._applied_time_data_cache.get(url)
        return data

    async def get_schedule(self, account_id: str) -> TimeLimitData | None:
        """
        Fetches and parses the master time limits for a given account.

        This includes the global weekly schedules, active overrides, rule
        revisions, and global downtime/schooltime toggles.
        """
        if account_id is None:
            _LOGGER.error("You must supply and account id")
            return None
        url = people_url(account_id, "timeLimit")
        data = await self._weekly_slot_cache.get(url)
        return data

    def clear_cache(self, account_id: str) -> None:
        """
        Clears the applied time limits and schedule caches for a given account.
        """
        url = people_url(account_id, "appliedTimeLimits")
        self._applied_time_data_cache.clear(url)
        url = people_url(account_id, "timeLimit")
        self._weekly_slot_cache.clear(url)


def parse_time_limits_payload(raw_data: list) -> TimeLimitData | None:
    """
    Master parser for the `timeLimit` endpoint.

    Extracts global rules, schedules, daily limits, overrides, and toggles
    by scanning the payload using shape-matching predicates.
    """
    parsed = TimeLimitData()

    if len(raw_data) > PAYLOAD_IDX_DATA and isinstance(
        raw_data[PAYLOAD_IDX_DATA], list
    ):
        data = raw_data[PAYLOAD_IDX_DATA]
        if not raw_data or not isinstance(raw_data, list) or len(raw_data) < 2:
            _LOGGER.error("Failed to retrieve or parse time limit data from cache.")
            return None

        # 1. Extract the revisions data
        if not data or not isinstance(data, list) or len(data) < 2:
            return None
        (
            parsed.bedtime_rule_id,
            parsed.bedtime_enabled,
            parsed.schooltime_rule_id,
            parsed.school_time_enabled,
        ) = _extract_revisions(data)

        # 2. extract schedule
        parsed.bedtime_schedule, parsed.school_time_schedule = _extract_schedules(
            data, parsed.bedtime_rule_id, parsed.schooltime_rule_id
        )
        # 3. get daily limits schedule
        parsed.daily_limits_enabled, parsed.daily_limits_schedule = (
            _extract_daily_limits_schedule(data)
        )
        # 4. get the overrides:
        parsed.overrides = _extract_overrides(data)

        # 5. get global_toggles:
        parsed.always_allow_downtime, parsed.always_allow_schooltime = (
            _extract_toggle_array(data)
        )
        _LOGGER.debug(
            "Parsed TimeLimitData: bedtime=%d slots (enabled=%s, rule=%s), "
            "school_time=%d slots (enabled=%s, rule=%s), "
            "daily_limits=%d slots (enabled=%s), overrides=%d events",
            len(parsed.bedtime_schedule),
            parsed.bedtime_enabled,
            parsed.bedtime_rule_id,
            len(parsed.school_time_schedule),
            parsed.school_time_enabled,
            parsed.schooltime_rule_id,
            len(parsed.daily_limits_schedule),
            parsed.daily_limits_enabled,
            len(parsed.overrides),
        )
        if parsed.bedtime_enabled and not parsed.bedtime_schedule:
            _LOGGER.warning(
                "Bedtime is enabled (rule %s), but 0 schedule slots were matched. "
                "Google payload shape may have changed.",
                parsed.bedtime_rule_id,
            )
            _audit_unmatched_time_windows(data, parsed.bedtime_rule_id)

        if parsed.school_time_enabled and not parsed.school_time_schedule:
            _LOGGER.warning(
                "School time is enabled (rule %s), but 0 schedule slots were matched. "
                "Google payload shape may have changed.",
                parsed.schooltime_rule_id,
            )
            _audit_unmatched_time_windows(data, parsed.schooltime_rule_id)
    return parsed


def parse_applied_limits_payload(raw_data: list) -> AppliedTimeLimitsData:
    """
    Master parser for the `appliedTimeLimits` endpoint.

    Unwraps the main payload and iterates through the device blocks, passing
    each to the device-specific parser.
    """
    parsed = AppliedTimeLimitsData()

    if len(raw_data) > PAYLOAD_IDX_DATA and isinstance(
        raw_data[PAYLOAD_IDX_DATA], list
    ):
        for device_data in raw_data[PAYLOAD_IDX_DATA]:
            if (
                not isinstance(device_data, list)
                or len(device_data) < DEVICE_IDX_DEVICE_ID
            ):
                continue
            new_device = parse_device_time_limits(device_data)
            if new_device:
                parsed.devices[new_device.device_id] = new_device

    return parsed


def parse_device_time_limits(device_data: list) -> DeviceData | None:
    """
    Parses a single device's data block from the `appliedTimeLimits` endpoint.

    Extracts the device ID, lock state, used minutes, daily limits, and
    time windows into a pure DeviceData object.
    """
    if not device_data:
        return None

    device = DeviceData()

    # 1. Grab Lock / Bonus state
    if (
        len(device_data)
        > DEVICE_IDX_LOCK_STATE  # belt and braces as DEVICE_IDX_LOCK_STATE is currently 0
        and device_data[DEVICE_IDX_LOCK_STATE] is not None
        and isinstance(device_data[DEVICE_IDX_LOCK_STATE], list)
        and len(device_data[DEVICE_IDX_LOCK_STATE]) > 2
    ):
        action_code = device_data[DEVICE_IDX_LOCK_STATE][LOCK_NODE_ACTION_IDX]
        if action_code == OVERRIDE_TYPE_LOCK:
            device.is_locked = True
        elif action_code == OVERRIDE_TYPE_BONUSTIME:
            device.bonus_seconds = _extract_bonus_time(
                device_data[DEVICE_IDX_LOCK_STATE]
            )
            if device.bonus_seconds > 0:
                device.is_bonus_active = True
        else:
            _LOGGER.debug("Unknown action code found in parse_device_time_limits.")
    # 2. Extract Device ID (using your existing helper)
    device.device_id = _extract_device_id(device_data)

    # 3. Extract Used Minutes
    if (
        len(device_data) > DEVICE_IDX_USED_MIN
        and isinstance(device_data[DEVICE_IDX_USED_MIN], str)
        and device_data[DEVICE_IDX_USED_MIN].isdigit()
    ):
        device.used_msec = int(device_data[DEVICE_IDX_USED_MIN])

    # 4. extract daily limits
    device.daily_limits = _extract_daily_limits(device_data)

    # 5. extract schedule
    device.time_windows = _extract_schedules(device_data)

    return device


def extract_nodes(data: Any, predicate: callable) -> list[Any]:
    """
    Recursively walks a nested JSON tree and returns all lists that match the given predicate.

    This is the core engine of the shape-hunting architecture, allowing data
    extraction regardless of where Google places it in the payload structure.
    """
    results = []
    if isinstance(data, list):
        if predicate(data):
            results.append(data)
        for item in data:
            results.extend(extract_nodes(item, predicate))
    return results


def _extract_device_id(device_data: list) -> str | None:
    """
    Safely extracts the device ID from a device data block, falling back to
    the override/lock block if the primary index is unavailable.
    """
    device_id = None
    if len(device_data) > DEVICE_IDX_DEVICE_ID and isinstance(
        device_data[DEVICE_IDX_DEVICE_ID], str
    ):
        device_id = device_data[DEVICE_IDX_DEVICE_ID]
    # Fallback: Position 0 contains the override/lock block which mirrors
    # the ID
    elif (
        len(device_data) > DEVICE_IDX_LOCK_STATE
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
    """
    Safely extracts the duration of an active bonus time grant in seconds.
    """
    if not lock_data or len(lock_data) <= PAYLOAD_IDX_BONUS_TIME:
        return 0
    # Safely extract the deeply nested bonus seconds
    try:
        bonus_seconds_str = lock_data[PAYLOAD_IDX_BONUS_TIME][0][0]
        if (
            isinstance(bonus_seconds_str, str) and bonus_seconds_str.isdigit()
        ) or isinstance(bonus_seconds_str, (int, float)):
            return int(bonus_seconds_str)
        else:
            _LOGGER.debug("_extract_bonus_time: unable to parse the bonus_seconds")

    except (IndexError, TypeError, ValueError) as err:
        _LOGGER.debug(
            "error attempting to extract the bonus seconds %s: %s", lock_data, err
        )
    return 0


def _extract_toggle_array(data: list) -> tuple[bool, bool] | tuple[None, None]:
    """
    Hunts for the global toggle array and extracts the 'Always allow downtime'
    and 'Always allow schooltime' boolean states.
    """
    toggle_arrays = extract_nodes(data, is_global_toggle)
    if len(toggle_arrays) > 1:
        _LOGGER.debug("Multiple toggle arrays found")
    elif len(toggle_arrays) == 0:
        _LOGGER.debug("No toggle arrays found")
        return None, None

    toggles = toggle_arrays[0]
    always_allow_downtime = False
    always_allow_schooltime = False
    if not isinstance(toggles, list):
        _LOGGER.debug("No valid toggle array found")
        return None, None
    for toggle in toggles:
        if isinstance(toggle, list) and len(toggle) >= 2:
            is_enabled = bool(toggle[0])
            mode = toggle[1]
            if mode == TOGGLE_ALWAYS_ALLOW_DOWNTIME:
                always_allow_downtime = is_enabled
            elif mode == TOGGLE_ALWAYS_ALLOW_SCHOOLTIME:
                always_allow_schooltime = is_enabled
    return always_allow_downtime, always_allow_schooltime


def _extract_daily_limits_schedule(data: list) -> tuple[bool, list[DailyLimit]]:
    """
    Hunts for daily limit configurations and deduplicates identical entries.
    """
    daily_limits = []
    daily_schedule_enabled = None
    for item in extract_nodes(data, is_daily_limit_schedule):
        try:
            last_mod = int(item[5])
        except (ValueError, TypeError, IndexError) as err:
            last_mod = 0
        daily_schedule_enabled = item[0] == STATE_ON
        for subitem in item[2]:
            if is_daily_limit(subitem):
                new_daily_limit = DailyLimit(
                    id=subitem[0],
                    day=subitem[1],
                    enabled=(subitem[2] == STATE_ON),
                    minutes=subitem[3],
                    last_modified=last_mod,
                )
                if new_daily_limit not in daily_limits:
                    daily_limits.append(new_daily_limit)
    return daily_schedule_enabled, daily_limits


def _extract_daily_limits(data: list) -> list[DailyLimit]:
    """
    Hunts for daily limit configurations and deduplicates identical entries.
    """
    daily_limits = []
    for item in extract_nodes(data, is_daily_limit):
        new_daily_limit = DailyLimit(
            id=item[0], day=item[1], enabled=(item[2] == STATE_ON), minutes=item[3]
        )
        if new_daily_limit not in daily_limits:
            daily_limits.append(new_daily_limit)
    return daily_limits


def _extract_overrides(data: list) -> list[OverrideEvent]:
    """
    Hunts for override events (locks, bonus times, schedule adjustments) and
    dynamically unpacks their payloads based on the override type.
    """
    overrides = []
    for item in extract_nodes(data, is_override_event):
        override_type = item[2]
        payload = None
        if override_type not in KNOWN_OVERRIDES:
            _LOGGER.debug("Unknown_override detected: %s: %s", override_type, item)
        event = OverrideEvent(
            override_id=item[0],
            applied_epoch_ms=int(item[1]),
            override_type=override_type,
            device_id=item[3],
        )
        try:
            if override_type != OVERRIDE_TYPE_LOCK:
                payload = next((x for x in reversed(item) if isinstance(x, list)), None)
                event.payload = payload

            if override_type != OVERRIDE_TYPE_LOCK and payload is None:
                _LOGGER.debug("payload not found when expected: %s", event)
                continue

            if override_type == OVERRIDE_TYPE_DAILYLIMIT and len(payload) >= 3:
                # Type 8: [state, minutes, day_id]
                event.state_flag = payload[0]
                event.duration = payload[1]
                event.day_id = payload[2]

            elif override_type == OVERRIDE_TYPE_SCHEDULE and len(payload) >= 4:
                # Type 9: [state, [start_h, start_m], [end_h, end_m], rule_id]
                event.state_flag = payload[0]
                event.start_time = time(payload[1][0], payload[1][1])
                event.end_time = time(payload[2][0], payload[2][1])
                event.day_id = payload[3]

            elif (
                override_type == OVERRIDE_TYPE_BONUSTIME
                and len(payload) >= 1
                and isinstance(payload[0], list)
            ):
                # Type 10: [['1800']]
                try:
                    event.duration = int(payload[0][0])
                except (ValueError, TypeError, IndexError) as err:
                    _LOGGER.debug(
                        "Failed to extract duration from payload %s: %s", payload, err
                    )
            elif (
                override_type == OVERRIDE_TYPE_BONUSTIME
                and len(payload) >= 1
                and isinstance(payload[0], list)
            ):
                # Type 10 (Android): [['1800', 0]] - seconds
                try:
                    event.duration = int(payload[0][0])
                except (ValueError, TypeError, IndexError) as err:
                    _LOGGER.debug(
                        "Failed to extract duration from payload %s: %s", payload, err
                    )

            elif override_type == OVERRIDE_TYPE_LOCKLATER and len(payload) >= 1:
                # Type 6 (ChromeOS): ["1800000"] - milliseconds
                try:
                    event.duration = int(payload[0]) // 1000
                except (ValueError, TypeError, IndexError) as err:
                    _LOGGER.debug(
                        "Failed to extract duration from payload %s: %s", payload, err
                    )
        except (ValueError, TypeError, IndexError) as err:
            _LOGGER.debug(
                "Failed to unpack override payload for type %d (raw payload: %s): %s",
                override_type,
                payload,
                err,
            )
        if event not in overrides:
            overrides.append(event)
    _audit_unmatched_overrides(data)
    return overrides


def _extract_schedules(
    data, bedtime_rule: str | None = None, schooltime_rule: str | None = None
) -> list[TimeWindow] | tuple[list[TimeWindow], list[TimeWindow]]:
    """
    Hunts for scheduled time windows.

    If `bedtime_rule` and `schooltime_rule` IDs are provided, it splits the
    found windows into a tuple of (bedtime_schedule, schooltime_schedule).
    Otherwise, returns a single flat list of all found schedules.
    """
    school_schedule = []
    bed_schedule = []
    full_schedule = []
    for item in extract_nodes(data, is_time_window):
        parent_rule = item[7] if isinstance(item[7], str) else None
        try:
            last_mod = int(item[6])
        except (ValueError, TypeError, IndexError) as err:
            last_mod = 0
        new_item = TimeWindow(
            slot_id=item[0],
            day=item[1],
            enabled=(item[2] == STATE_ON),
            start=time(item[3][0], item[3][1]),
            end=time(item[4][0], item[4][1]),
            last_modified=last_mod,
            parent_rule_id=parent_rule,
        )
        if new_item.parent_rule_id == bedtime_rule and new_item not in bed_schedule:
            bed_schedule.append(new_item)
        if (
            new_item.parent_rule_id == schooltime_rule
            and new_item not in school_schedule
        ):
            school_schedule.append(new_item)
        if (
            bedtime_rule is not None
            and schooltime_rule is not None
            and new_item.parent_rule_id != bedtime_rule
            and new_item.parent_rule_id != schooltime_rule
        ):
            _LOGGER.debug("Unknown rule_id detected in schedule %s", new_item)
        if new_item not in full_schedule:
            full_schedule.append(new_item)
    if bedtime_rule is not None and schooltime_rule is not None:
        return bed_schedule, school_schedule
    return full_schedule


def _extract_revisions(data: list) -> tuple[str, bool, str, bool]:
    """
    Hunts for rule revisions and determines the active bedtime and schooltime
    rules by comparing their UNIX timestamps.

    Returns: (bedtime_rule_id, bedtime_enabled, schooltime_rule_id, school_time_enabled)
    """
    latest_bedtime_ts = -1
    latest_schooltime_ts = -1
    bedtime_rule_id = ""
    bedtime_enabled = False
    schooltime_rule_id = ""
    school_time_enabled = False
    for rev in extract_nodes(data, is_revision):
        rule_id, type_flag, state_flag, ts_data = rev
        is_enabled = state_flag == STATE_ON
        # Safely extract the timestamp from the [timestamp, nanos] list
        try:
            ts = int(ts_data[0]) if ts_data else 0
        except (ValueError, TypeError, IndexError) as err:
            _LOGGER.debug(
                "Failed to extract duration from payload %s: %s", ts_data, err
            )
            ts = 0
        # Only update if this revision is NEWER than what we already found
        if type_flag == TYPE_BEDTIME and ts >= latest_bedtime_ts:
            bedtime_rule_id = rule_id
            bedtime_enabled = is_enabled
            latest_bedtime_ts = ts
        elif type_flag == TYPE_SCHOOLTIME and ts >= latest_schooltime_ts:
            schooltime_rule_id = rule_id
            school_time_enabled = is_enabled
            latest_schooltime_ts = ts
    return bedtime_rule_id, bedtime_enabled, schooltime_rule_id, school_time_enabled


def is_revision(item: Any) -> bool:
    """
    Predicate matching a rule revision event.
    Shape: ["uuid", type_flag, state_flag, [timestamp, nanos]]
    """
    return (
        isinstance(item, list)
        and len(item) == 4
        and isinstance(item[0], str)
        and len(item[0]) > 30
        and item[1] in (TYPE_BEDTIME, TYPE_SCHOOLTIME)
        and item[2] in (STATE_OFF, STATE_ON)
        and isinstance(item[3], list)
    )


def is_daily_limit_schedule(item: Any) -> bool:
    return (
        isinstance(item, list)
        and len(item) > 3
        and isinstance(item[2], list)
        and any(is_daily_limit(sub_item) for sub_item in item[2])
        and isinstance(item[0], int)
    )


def is_daily_limit(item: Any) -> bool:
    """
    Predicate matching a daily limit block.
    Shape: ["uuid", day, state_flag, minutes, ...]
    """
    return (
        isinstance(item, list)
        and len(item) == 6
        and isinstance(item[0], str)
        and len(item[0]) == UUID_LENGTH
        and isinstance(item[1], int)  # Day
        and isinstance(item[2], int)  # State Flag
        and isinstance(item[3], int)  # Minutes
    )


def is_time_window(item: Any) -> bool:
    """
    Predicate matching a scheduled time window (bedtime or schooltime).
    Shape: ["slot_id", day, state_flag, [start_h, start_m], [end_h, end_m], ...]
    """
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


def is_override_event(item: Any) -> bool:
    """
    Predicate matching an override event by checking its leading fields.
    Shape: ["uuid", "timestamp", override_type, "device_id", ...]
    """
    return (
        isinstance(item, list)
        and len(item) >= 4
        and isinstance(item[0], str)
        and len(item[0]) == UUID_LENGTH
        and isinstance(item[1], str)
        and item[1].isdigit()  # Timestamp
        and isinstance(item[2], int)
        and item[2] in KNOWN_OVERRIDES
        and isinstance(item[3], str)  # Device ID (can be empty string)
    )


def is_global_toggle(item: Any) -> bool:
    """
    Predicate matching a global settings toggle.
    Shape: [[int,int],[int,int]]
    """
    return (
        isinstance(item, list)
        and 2 == len(item)
        and isinstance(item[0], list)
        and isinstance(item[1], list)
        and len(item[0]) == 2
        and len(item[1]) == 2
        and isinstance(item[0][0], int)
        and item[0][0] in (0, 1)
        and isinstance(item[0][1], int)
        and item[0][1] in (TOGGLE_ALWAYS_ALLOW_DOWNTIME, TOGGLE_ALWAYS_ALLOW_SCHOOLTIME)
        and isinstance(item[1][0], int)
        and item[1][0] in (0, 1)
        and isinstance(item[1][1], int)
        and item[1][1] in (TOGGLE_ALWAYS_ALLOW_DOWNTIME, TOGGLE_ALWAYS_ALLOW_SCHOOLTIME)
    )


def _audit_unmatched_time_windows(data: list, target_rule_id: str | None) -> None:
    """Audit payload arrays that resemble time windows but failed is_time_window."""
    for item in extract_nodes(data, lambda x: isinstance(x, list) and len(x) >= 4):
        if isinstance(item[0], str) and (
            len(item[0]) == UUID_LENGTH or item[0].startswith(("CAEQ", "CAMQ"))
        ):
            if is_time_window(item):
                continue
            reasons = []
            if len(item) != 8:
                reasons.append(f"length={len(item)} (expected 8)")
            if len(item) > 1 and not (
                isinstance(item[1], int) and item[1] in range(1, 8)
            ):
                reasons.append(f"day={item[1]!r} (expected int 1-7)")
            if len(item) > 2 and item[2] not in (STATE_OFF, STATE_ON):
                reasons.append(f"state_flag={item[2]!r} (expected 1 or 2)")
            if len(item) > 3 and not (isinstance(item[3], list) and len(item[3]) == 2):
                reasons.append(f"start_time={item[3]!r} (expected [H, M])")
            if len(item) > 4 and not (isinstance(item[4], list) and len(item[4]) == 2):
                reasons.append(f"end_time={item[4]!r} (expected [H, M])")

            _LOGGER.debug(
                "Unmatched candidate time window node: %s | Failure reasons: %s",
                item,
                ", ".join(reasons) if reasons else "unknown validation failure",
            )


def _audit_unmatched_overrides(data: list) -> None:
    """Audit payload arrays that resemble overrides but failed is_override_event."""
    for item in extract_nodes(data, lambda x: isinstance(x, list) and len(x) >= 3):
        if isinstance(item[0], str) and len(item[0]) == UUID_LENGTH:
            if (
                is_override_event(item)
                or is_time_window(item)
                or is_daily_limit(item)
                or is_revision(item)
            ):
                continue

            reasons = []
            if len(item) < 4:
                reasons.append(f"length={len(item)} (expected >= 4)")
            if len(item) > 1 and not (isinstance(item[1], str) and item[1].isdigit()):
                reasons.append(f"timestamp={item[1]!r} (expected numeric string)")
            if len(item) > 2 and item[2] not in KNOWN_OVERRIDES:
                reasons.append(
                    f"override_type={item[2]!r} (expected one of {KNOWN_OVERRIDES})"
                )

            _LOGGER.debug(
                "Unmatched candidate override node: %s | Failure reasons: %s",
                item,
                ", ".join(reasons) if reasons else "unknown validation failure",
            )
