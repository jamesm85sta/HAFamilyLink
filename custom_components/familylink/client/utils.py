import base64
import re
from typing import Any
import logging
from homeassistant.util import dt as dt_util


from ..const import DOMAIN
from .const import BASE_URL

from custom_components.familylink.schedules import (
    parse_window_schedule_items,
    SCHOOL_TIME_CODE_PREFIX,
    BEDTIME_CODE_PREFIX,
)

from custom_components.familylink.const import (
    LOGGER_NAME,
)

_LOGGER = logging.getLogger(LOGGER_NAME)


def validate_id(value: str, name: str = "ID") -> str:
    """Validate that an ID is safe for URL interpolation."""
    if not value or not re.match(r"^[a-zA-Z0-9_\-]+$", value):
        raise ValueError(f"Invalid {name}: contains disallowed characters")
    return value


def slot_id_rule_type(slot_id: str) -> int | None:
    """Decode the rule type from a base64 protobuf slot id.

    Ids look like "CAEQAQ" (bedtime) or "CAMQASIk..." (school time, with an
    embedded UUID). Both decode to {field1: <rule type>, field2: <day>, ...};
    field 1 is what tells the two apart. Returns None if the id doesn't
    decode to the expected shape.
    """
    try:
        raw = base64.urlsafe_b64decode(slot_id + "=" * (-len(slot_id) % 4))
    except ValueError, TypeError:
        return None
    # Expect field 1, varint (tag byte 0x08) as the first field.
    if len(raw) < 2 or raw[0] != 0x08:
        return None
    return raw[1]


def is_bedtime_slot_row(row: Any, day: int) -> bool:
    """Return true for a weekly BEDTIME row of `day`.

    The same response carries three row kinds, and an id-prefix or
    first-match test cannot separate them:

        bedtime	  ["CAEQAQ", 1, 2, [2,0], [7,0], ...]	type 1, window
        school time  ["CAMQASIk…", 1, 2, [8,0], [15,0], …]  type 3, SAME shape
        daily limit  ["CAEQAQ", 1, 2, 480, ...]			 same id, minutes

    Bedtime and school-time rows live in one list, so only the decoded rule
    type distinguishes them; the daily-limit row reuses the bedtime id, so
    the [h, m] window shape is what excludes it.
    """
    UUID_RE = re.compile(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        re.IGNORECASE,
    )
    if not (isinstance(row, list) and len(row) >= 5):
        return False

    slot_id = row[0]
    if not (isinstance(slot_id, str) and UUID_RE.match(slot_id)):
        return False

    if type(row[1]) is not int or row[1] != day:
        return False

    def _is_hm(value: Any) -> bool:
        return (
            isinstance(value, list)
            and len(value) == 2
            and type(value[0]) is int
            and type(value[1]) is int
            and 0 <= value[0] <= 23
            and 0 <= value[1] <= 59
        )

    return _is_hm(row[3]) and _is_hm(row[4])


def parse_schedules(data: list, today_day_code: str):
    # Parse bedtime and schooltime schedules
    bedtime_schedule = []
    school_time_schedule = []

    # The response structure after unwrapping is:
    # data = [bedtime_config, daily_limit_config, history, None, [1], [current_states]]
    # Index 0: bedtime schedules
    # Index 1: daily limit + school time schedules
    # Index -1 (5): current states (revisions for bedtime/schooltime)

    # Extract bedtime AND school time schedules.
    #
    # Both live in the SAME flat list at data[0][1], distinguished by
    # the opaque code prefix on each item (CAEQ* = bedtime window,
    # CAMQ* = school time window). The real (live, un-anonymized)
    # response confirms data[0] is:
    #   [stateFlag, [ <flat list of schedule items> ], ts, ts, 1]
    # so data[0][0] is the INTEGER stateFlag (2=ON/1=OFF), NOT a
    # nested list. The previous code expected data[0][0] to be a list
    # and required `isinstance(data[0][0], list)`, which was always
    # False here — so neither schedule was ever parsed (issue #113).
    #
    # data[1] is the daily-limit-MINUTES config — it does NOT contain
    # CAMQ school-time windows, so the old school-time branch reading
    # data[1][0][2] also found 0 schedules.
    #
    # Row shapes and the prefix contract live in schedules.py.
    if isinstance(data, list) and len(data) > 0 and isinstance(data[0], list):
        bedtime_config = data[0]
        # schedules are the flat list at index 1
        if len(bedtime_config) > 1:
            bedtime_schedule = parse_window_schedule_items(
                bedtime_config[1],
                BEDTIME_CODE_PREFIX,
            )
            school_time_schedule = parse_window_schedule_items(
                bedtime_config[1],
                SCHOOL_TIME_CODE_PREFIX,
            )

    # Parse revisions to get ON/OFF state and rule IDs
    # Revisions are in the last element of data, containing items with format:
    # ["uuid", type_flag, state_flag, [timestamp, nanos]]
    # type_flag: 1=bedtime, 2=schooltime
    # state_flag: 2=ON, 1=OFF
    # NOTE: Revisions have EXACTLY 4 elements (schedules have 7+)
    bedtime_enabled = False
    school_time_enabled = False
    bedtime_rule_id = None
    schooltime_rule_id = None

    # Look for revisions in the last element of data
    revisions_found = False
    if isinstance(data, list) and len(data) > 0:
        _LOGGER.debug("[REVISION DEBUG] Data array has %d elements", len(data))
        # Search backwards from the end to find revision list
        for idx in range(len(data) - 1, -1, -1):
            element = data[idx]
            _LOGGER.debug(
                "[REVISION DEBUG] Checking data[%s], type=%s, is_list=%s",
                idx,
                type(element),
                isinstance(element, list),
            )
            if not isinstance(element, list):
                continue

            _LOGGER.debug(
                "[REVISION DEBUG] data[%s] is a list with %d items",
                idx,
                len(element),
            )

            # Filter to only revision items (exactly 4 elements with timestamp list at end)
            # This excludes schedule items which have 7+ elements
            revision_candidates = [
                item
                for item in element
                if isinstance(item, list)
                and len(item) == 4
                and isinstance(item[3], list)
            ]

            _LOGGER.debug(
                "[REVISION DEBUG] Found %d candidates at index %s",
                len(revision_candidates),
                idx,
            )
            if len(revision_candidates) > 0:
                _LOGGER.debug("[REVISION DEBUG] Candidates: %s", revision_candidates)

            # Check if these look like valid revisions
            if len(revision_candidates) > 0:
                valid_revisions = [
                    item
                    for item in revision_candidates
                    if (
                        isinstance(item[0], str)
                        and len(item[0]) > 30  # UUID
                        and isinstance(item[1], int)
                        and item[1] in [1, 2]  # type_flag
                        and isinstance(item[2], int)
                        and item[2] in [1, 2]
                    )  # state_flag
                ]

                _LOGGER.debug(
                    "[REVISION DEBUG] %d valid revisions after validation",
                    len(valid_revisions),
                )
                if len(valid_revisions) > 0:
                    _LOGGER.debug(
                        "Found %d revision entries at index %s",
                        len(valid_revisions),
                        idx,
                    )
                    for revision in valid_revisions:
                        rule_id = revision[0]
                        type_flag = revision[1]
                        state_flag = revision[2]

                        if type_flag == 1:  # downtime/bedtime
                            bedtime_enabled = state_flag == 2
                            bedtime_rule_id = rule_id
                            _LOGGER.debug(
                                "Found bedtime revision: rule_id=%s, type=%s, state=%s, enabled=%s",
                                rule_id,
                                type_flag,
                                state_flag,
                                bedtime_enabled,
                            )
                            revisions_found = True
                        elif type_flag == 2:  # schooltime
                            school_time_enabled = state_flag == 2
                            schooltime_rule_id = rule_id
                            _LOGGER.debug(
                                "Found schooltime revision: rule_id=%s, type=%s, state=%s, enabled=%s",
                                rule_id,
                                type_flag,
                                state_flag,
                                school_time_enabled,
                            )
                            revisions_found = True
                    break

    if not revisions_found:
        _LOGGER.debug("No revision data found in response")

    # Today-effective bedtime state (issue #113).
    #
    # The weekly revision above is NOT what's applied on the child
    # device when a "Only today" override has been posted. The web app
    # pairs every weekly toggle with a per-day type-9 override, and that
    # override is what actually arbitrates today. It lives in this same
    # timeLimit response as an item whose [2] == 9 and whose payload is
    # [action, [startH,startM], [endH,endM], "CAEQxx"] (action 2=ON,
    # 1=OFF; the trailing CAEQ* string is the day_code). This is exactly
    # the structure we POST in async_set_bedtime / the bedtime override
    # helpers — here we read it back so the switch reflects Google's
    # applied state instead of the weekly-only revision.
    #
    # Default to the weekly value; override only when an override for
    # TODAY's day_code is present.
    #
    # IMPORTANT: Google does NOT replace overrides keyed by day_code —
    # it APPENDS. The response can therefore carry several type-9
    # overrides for the same day with conflicting actions, in no
    # particular order (verified live: same CAEQBQ day with action 2,
    # 1, 1, 2 at increasing timestamps). The effective one is the
    # MOST RECENT, identified by the override's own timestamp at
    # item[1] (epoch ms string) — NOT the last in iteration order.
    # Picking by list position silently read a stale override and
    # made the switch ignore a fresh "Only today" toggle.
    bedtime_enabled_today = bedtime_enabled

    if today_day_code and isinstance(data, list):
        latest_ts = -1
        latest_action = None
        for element in data:
            if not isinstance(element, list):
                continue
            for item in element:
                # Bedtime override: [uuid, ts, 9, ..., [action,[h,m],[h,m],code]]
                if not (isinstance(item, list) and len(item) > 2 and item[2] == 9):
                    continue
                override_payload = next(
                    (
                        p
                        for p in item
                        if isinstance(p, list)
                        and len(p) == 4
                        and isinstance(p[3], str)
                        and p[3].startswith("CAEQ")
                    ),
                    None,
                )
                if override_payload is None:
                    continue
                action = override_payload[0]
                code = override_payload[3]
                if code != today_day_code or action not in (1, 2):
                    continue
                # Override timestamp at item[1] (epoch ms as string).
                try:
                    ts = int(item[1]) if len(item) > 1 else -1
                except ValueError, TypeError:
                    ts = -1
                if ts >= latest_ts:
                    latest_ts = ts
                    latest_action = action
        if latest_action is not None:
            bedtime_enabled_today = latest_action == 2
            _LOGGER.debug(
                "Most recent bedtime override for today (day_code=%s, ts=%s): action=%s -> bedtime_enabled_today=%s (weekly was %s)",
                today_day_code,
                latest_ts,
                latest_action,
                bedtime_enabled_today,
                bedtime_enabled,
            )
        _LOGGER.info(
            "Time limit rules: bedtime_enabled=%s (rule_id=%s, %d schedules), bedtime_enabled_today=%s, school_time_enabled=%s (rule_id=%s, %d schedules)",
            bedtime_enabled,
            bedtime_rule_id,
            len(bedtime_schedule),
            bedtime_enabled_today,
            school_time_enabled,
            schooltime_rule_id,
            len(school_time_schedule),
        )
    return {
        "bedtime_enabled": bedtime_enabled,
        "school_time_enabled": school_time_enabled,
        # Effective state for today, after applying the per-day type-9
        # override if one exists for today (issue #113). Falls back to
        # the weekly value when no override is posted for today.
        "bedtime_enabled_today": bedtime_enabled_today,
        "bedtime_schedule": bedtime_schedule,
        "school_time_schedule": school_time_schedule,
        "bedtime_rule_id": bedtime_rule_id,
        "schooltime_rule_id": schooltime_rule_id,
    }


@staticmethod
def parse_device_time_limits(device_id: str, device_data: list) -> dict[str, Any]:
    # Initialize device data
    device_info = {
        "total_allowed_minutes": 0,
        "used_minutes": 0,
        "remaining_minutes": 0,
        "daily_limit_enabled": False,
        "daily_limit_minutes": 0,
        "bedtime_window": None,
        "schooltime_window": None,
        "bedtime_active": False,
        "schooltime_active": False,
        "bonus_minutes": 0,
        "bonus_override_id": None,
        "bedtime_enabled_today": False,
        "schooltime_enabled_today": False,
    }

    # Parse bonus override (device_data[0] if it exists and type == 10)
    # Structure: [override_id, timestamp, type, device_id, ..., [[duration_seconds]]]
    if device_data[0] and isinstance(device_data[0], list) and len(device_data[0]) > 13:
        override_type = device_data[0][2] if len(device_data[0]) > 2 else None
        if override_type == 10:  # Type 10 = time bonus
            override_id = device_data[0][0]
            override_device_id = device_data[0][3]

            # Parse bonus duration from position [13][0][0] (seconds string)
            if (
                len(device_data[0]) > 13
                and isinstance(device_data[0][13], list)
                and len(device_data[0][13]) > 0
                and isinstance(device_data[0][13][0], list)
                and len(device_data[0][13][0]) > 0
            ):
                bonus_seconds_str = device_data[0][13][0][0]
                if isinstance(bonus_seconds_str, str) and bonus_seconds_str.isdigit():
                    bonus_seconds = int(bonus_seconds_str)
                    bonus_minutes_from_override = bonus_seconds // 60

                    device_info["bonus_override_id"] = override_id
                    # Store bonus minutes from override
                    device_info["bonus_minutes"] = bonus_minutes_from_override
                    _LOGGER.debug(
                        "Device %s: Found bonus override - id=%s, duration=%smin (%ss)",
                        override_device_id,
                        override_id,
                        bonus_minutes_from_override,
                        bonus_seconds,
                    )

    # Parse time data from positions 19-20
    # Position 19: appears to contain remaining time when bonus is active
    # Position 20: used time on daily_limit (ms string)
    if len(device_data) > 20:
        # Log position 19 for debugging
        if isinstance(device_data[19], str) and device_data[19].isdigit():
            pos19_ms = int(device_data[19])
            pos19_mins = pos19_ms // 60000
            _LOGGER.debug(
                "Device %s: Position 19 contains %s minutes (%s ms) - override_id=%s",
                device_id,
                pos19_mins,
                pos19_ms,
                device_info.get("bonus_override_id"),
            )

        # Parse used time from position 20
        if isinstance(device_data[20], str) and device_data[20].isdigit():
            used_ms = int(device_data[20])
            device_info["used_minutes"] = used_ms // 60000
            _LOGGER.debug(
                "Device %s: Used time = %s minutes (%s ms)",
                device_id,
                device_info["used_minutes"],
                used_ms,
            )

    # Parse windows and CAEQBg/CAMQ tuples
    # Look for bedtime window (indices vary, usually around 3-10)
    # Look for schooltime window
    # Look for CAEQBg (daily limit) tuple
    # Format: ["CAEQBg", day, stateFlag, minutes_or_hours, ...]
    _LOGGER.debug(
        "Device %s: device_data has %d elements",
        device_id,
        len(device_data),
    )
    _LOGGER.debug(
        "Device %s: First 10 elements (types): %s",
        device_id,
        [type(x).__name__ for x in device_data[:10]],
    )

    # Get current day of week (1=Monday, 7=Sunday)
    current_day = dt_util.now().isoweekday()
    _LOGGER.debug("Device %s: Current day of week: %s", device_id, current_day)

    for idx, item in enumerate(device_data):
        if isinstance(item, list) and len(item) >= 4:
            _LOGGER.debug(
                "Device %s: item[%s] is list with %d elements, first element: %s",
                device_id,
                idx,
                len(item),
                item[0],
            )
            if isinstance(item[0], str):
                first_elem = item[0]
                is_caeq = first_elem.startswith("CAEQ")
                is_camq = first_elem.startswith("CAMQ")
                is_known_prefix = is_caeq or is_camq
                is_uuid = len(first_elem) == 36 and first_elem.count("-") == 4

                if is_uuid:
                    _LOGGER.debug(
                        "Device %s: UUID-format identifier detected at index %s: "
                        "%s (tuple length=%s)",
                        device_id,
                        idx,
                        first_elem,
                        len(item),
                    )

                if is_known_prefix or is_uuid:
                    if len(item) == 6:
                        # Daily limit: ["CAEQ*"/UUID, day, stateFlag, minutes, createdMs, updatedMs]
                        day = item[1] if len(item) > 1 else None
                        state_flag = item[2] if len(item) > 2 else None
                        minutes = item[3] if len(item) > 3 else None

                        _LOGGER.debug(
                            "Device %s: Found daily limit at index %s: "
                            "id=%s, day=%s, state_flag=%s, minutes=%s",
                            device_id,
                            idx,
                            first_elem,
                            day,
                            state_flag,
                            minutes,
                        )

                        # Daily limit is ACTIVE only if:
                        # 1. It's for the CURRENT day
                        # 2. Index < 10 (active section, not config/historical)
                        # 3. state_flag == 2 (enabled)
                        if (
                            isinstance(day, int)
                            and isinstance(state_flag, int)
                            and isinstance(minutes, int)
                        ):
                            if day == current_day:
                                is_active_position = idx < 10
                                is_enabled_flag = state_flag == 2
                                daily_enabled = is_active_position and is_enabled_flag

                                device_info["daily_limit_enabled"] = daily_enabled
                                device_info["daily_limit_minutes"] = minutes

                                _LOGGER.debug(
                                    "Device %s: CURRENT DAY (%s) daily_limit - index=%s, position_active=%s, state_flag=%s, enabled_flag=%s, FINAL enabled=%s, minutes=%s",
                                    device_id,
                                    day,
                                    idx,
                                    is_active_position,
                                    state_flag,
                                    is_enabled_flag,
                                    daily_enabled,
                                    minutes,
                                )
                    elif len(item) == 8:
                        # Time window (8 elements): could be bedtime or schooltime
                        # For CAEQ prefix -> bedtime
                        # For CAMQ prefix -> schooltime
                        # For UUID -> determine by structure: if bedtime not yet set, parse as bedtime; otherwise schooltime
                        day = item[1] if len(item) > 1 else None
                        state_flag = item[2] if len(item) > 2 else None
                        start_time = item[3] if len(item) > 3 else None
                        end_time = item[4] if len(item) > 4 else None

                        parse_as_bedtime = is_caeq or (
                            is_uuid and device_info["bedtime_window"] is None
                        )
                        parse_as_schooltime = is_camq or (
                            is_uuid and not parse_as_bedtime
                        )

                        if parse_as_bedtime:
                            window_type = "bedtime"
                        elif parse_as_schooltime:
                            window_type = "schooltime"
                        else:
                            window_type = "unknown"

                        _LOGGER.debug(
                            "Device %s: %s is %s window (8 elements) - day=%s, state_flag=%s, start=%s, end=%s",
                            device_id,
                            first_elem,
                            window_type,
                            day,
                            state_flag,
                            start_time,
                            end_time,
                        )

                        # Parse time window if it's for current day and enabled
                        if (
                            isinstance(day, int)
                            and day == current_day
                            and isinstance(state_flag, int)
                            and state_flag == 2
                            and isinstance(start_time, list)
                            and len(start_time) == 2
                            and isinstance(end_time, list)
                            and len(end_time) == 2
                        ):
                            # Convert [HH, MM] to epoch milliseconds for today
                            now = dt_util.now()
                            start_hour, start_min = (
                                start_time[0],
                                start_time[1],
                            )
                            end_hour, end_min = (
                                end_time[0],
                                end_time[1],
                            )

                            # Create datetime objects for start and end
                            start_dt = now.replace(
                                hour=start_hour,
                                minute=start_min,
                                second=0,
                                microsecond=0,
                            )
                            end_dt = now.replace(
                                hour=end_hour,
                                minute=end_min,
                                second=0,
                                microsecond=0,
                            )

                            # If end time is before start time, it crosses midnight (e.g., 20:55 -> 10:00)
                            if end_hour < start_hour or (
                                end_hour == start_hour and end_min < start_min
                            ):
                                window_active = (now >= start_dt) or (now < end_dt)
                            else:
                                window_active = start_dt <= now < end_dt

                            window_data = {
                                "start_ms": int(start_dt.timestamp() * 1000),
                                "end_ms": int(end_dt.timestamp() * 1000),
                            }

                            if parse_as_bedtime:
                                device_info["bedtime_window"] = window_data
                                device_info["bedtime_active"] = window_active
                                # An enabled bedtime rule exists for today on this
                                # device — switch must show ON regardless of weekly
                                # revision (issue #114).
                                device_info["bedtime_enabled_today"] = True

                                _LOGGER.debug(
                                    "Device %s: Bedtime window parsed - start=%02d:%02d, end=%02d:%02d, current_time=%s, active=%s",
                                    device_id,
                                    start_hour,
                                    start_min,
                                    end_hour,
                                    end_min,
                                    now.strftime("%H:%M"),
                                    window_active,
                                )
                            elif parse_as_schooltime:
                                device_info["schooltime_window"] = window_data
                                device_info["schooltime_active"] = window_active
                                device_info["schooltime_enabled_today"] = True

                                _LOGGER.debug(
                                    "Device %s: Schooltime window parsed - start=%02d:%02d, end=%02d:%02d, current_time=%s, active=%s",
                                    device_id,
                                    start_hour,
                                    start_min,
                                    end_hour,
                                    end_min,
                                    now.strftime("%H:%M"),
                                    window_active,
                                )

        # Look for window objects (arrays with 2 epoch timestamps)
        elif isinstance(item, list) and len(item) == 2:
            if all(isinstance(x, (int, str)) for x in item):
                try:
                    start_ms = int(item[0]) if isinstance(item[0], str) else item[0]
                    end_ms = int(item[1]) if isinstance(item[1], str) else item[1]
                    # Heuristic: if both are large epoch ms values
                    if start_ms > 1000000000000 and end_ms > 1000000000000:
                        # First window = bedtime, second = schooltime (heuristic)
                        if device_info["bedtime_window"] is None:
                            device_info["bedtime_window"] = {
                                "start_ms": start_ms,
                                "end_ms": end_ms,
                            }
                            device_info["bedtime_active"] = True
                            device_info["bedtime_enabled_today"] = True
                            _LOGGER.debug(
                                "Device %s: bedtime window %s-%s",
                                device_id,
                                start_ms,
                                end_ms,
                            )
                        elif device_info["schooltime_window"] is None:
                            device_info["schooltime_window"] = {
                                "start_ms": start_ms,
                                "end_ms": end_ms,
                            }
                            device_info["schooltime_active"] = True
                            device_info["schooltime_enabled_today"] = True
                            _LOGGER.debug(
                                "Device %s: schooltime window %s-%s",
                                device_id,
                                start_ms,
                                end_ms,
                            )
                except ValueError, TypeError:
                    pass

    # Calculate total_allowed_minutes and remaining_minutes
    # IMPORTANT: Bonus REPLACES normal time, it doesn't add to it!
    # - If bonus > 0: remaining = bonus only
    # - If bonus == 0: remaining = max(0, daily_limit - used)
    # ALSO calculate daily_limit_remaining (without bonus) for Daily Limit Reached sensor
    if device_info.get("daily_limit_enabled", False):
        daily_limit_mins = device_info.get("daily_limit_minutes", 0)
        bonus_mins = device_info.get("bonus_minutes", 0)
        used_mins = device_info.get("used_minutes", 0)

        if daily_limit_mins > 0:
            # ALWAYS calculate daily_limit_remaining (ignoring bonus)
            # This is used by "Daily Limit Reached" binary sensor
            device_info["daily_limit_remaining"] = max(0, daily_limit_mins - used_mins)

            if bonus_mins > 0:
                # Bonus is active: bonus REPLACES normal time
                device_info["total_allowed_minutes"] = bonus_mins
                device_info["remaining_minutes"] = bonus_mins
                _LOGGER.debug(
                    "Device %s: BONUS ACTIVE - bonus=%s min (from override), daily_limit=%s min, used=%s min, daily_limit_remaining=%s min",
                    device_id,
                    bonus_mins,
                    daily_limit_mins,
                    used_mins,
                    device_info["daily_limit_remaining"],
                )
            else:
                # No bonus: use daily_limit - used
                device_info["total_allowed_minutes"] = daily_limit_mins
                device_info["remaining_minutes"] = max(0, daily_limit_mins - used_mins)
                _LOGGER.debug(
                    "Device %s: NO BONUS - daily_limit=%s, used=%s, remaining=%s",
                    device_id,
                    daily_limit_mins,
                    used_mins,
                    device_info["remaining_minutes"],
                )
    return device_info


def people_url(account_id: str, suffix: str) -> str:
    """Build a /people/{account_id}/... URL with a validated account ID."""
    validate_id(account_id, "account_id")
    return f"{BASE_URL}/people/{account_id}/{suffix}"
