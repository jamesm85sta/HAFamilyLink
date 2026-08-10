import base64
import logging
import re
from typing import Any

from homeassistant.util import dt as dt_util

from .const import BASE_URL
from custom_components.familylink.const import LOGGER_NAME
from homeassistant.exceptions import ServiceValidationError
from homeassistant.core import HomeAssistant
from custom_components.familylink.const import DOMAIN
from homeassistant.helpers import device_registry as dr

_LOGGER = logging.getLogger(LOGGER_NAME)

# --- API Constants ---
# Type Flags
TYPE_BEDTIME = 1
TYPE_SCHOOLTIME = 2

# State Flags
STATE_ON = 2
STATE_OFF = 1

# Override Flags
OVERRIDE_TYPE = 9
OVERRIDE_TYPE_BONUS = 10

ACTIVE_LIMIT_INDEX_THRESHOLD = 10
EPOCH_MS_HEURISTIC_THRESHOLD = 1_000_000_000_000


async def async_resolve_device_ids(
    hass, family_manager, device_ids: str | list[str] | None
) -> list[list[str]]:
    """Resolve a device ID, comma-separated IDs, list of IDs, or 'all'
    into a unique list of [account_id, google_device_id] pairs.
    """
    if not device_ids:
        raise ServiceValidationError("A device ID must be supplied.")

    if isinstance(device_ids, str):
        device_id_list = [d.strip() for d in device_ids.split(",") if d.strip()]
    elif isinstance(device_ids, list):
        device_id_list = [str(d).strip() for d in device_ids if str(d).strip()]
    else:
        raise ServiceValidationError(
            "Device IDs must be a string, comma-separated string, or a list."
        )

    if not device_id_list:
        raise ServiceValidationError("No valid device IDs provided.")

    # Use a set of tuples to automatically handle deduplication
    resolved_pairs = set()

    # Check for the 'all' keyword
    if any(item.lower() == "all" for item in device_id_list):
        children = await family_manager.async_get_all_supervised_children()
        for child in children:
            child_id = child["id"]
            childs_devices = get_google_device_ids_from_child_id(hass, child_id)
            for g_device_id in childs_devices:
                resolved_pairs.add((child_id, g_device_id))
    else:
        for device in device_id_list:
            account_id, g_device_id = extract_ids_from_device(
                hass, device, require_device_id=False
            )
            if not g_device_id:  # Assume this is a child, find all of their devices
                childs_devices = get_google_device_ids_from_child_id(hass, account_id)
                for g_dev in childs_devices:
                    resolved_pairs.add((account_id, g_dev))
            else:
                resolved_pairs.add((account_id, g_device_id))

    if not resolved_pairs:
        raise ServiceValidationError(
            "Could not resolve any valid account IDs from the selected devices."
        )
    # Convert back to list of lists for downstream consumption
    return [list(pair) for pair in resolved_pairs]


async def async_resolve_account_ids(
    hass, family_manager, device_ids: str | list[str] | None
) -> list[str]:
    """Resolve a device ID, comma-separated IDs, list of IDs, or 'all' into a unique list of account IDs.

    Can be called by any manager or service handler across the entire integration.
    """
    if not device_ids:
        raise ServiceValidationError(
            "A device or child ID must be supplied, or use 'all' to apply to all children."
        )

    if isinstance(device_ids, str):
        device_id_list = [d.strip() for d in device_ids.split(",") if d.strip()]
    elif isinstance(device_ids, list):
        device_id_list = [str(d).strip() for d in device_ids if str(d).strip()]
    else:
        raise ServiceValidationError(
            "Device IDs must be a string, comma-separated string, or a list."
        )

    if not device_id_list:
        raise ServiceValidationError("No valid device IDs provided.")

    # Check for the 'all' keyword
    if any(item.lower() == "all" for item in device_id_list):
        children = await family_manager.async_get_all_supervised_children()
        return [child["id"] for child in children]

    account_ids = []
    for device in device_id_list:
        account_id, _ = extract_ids_from_device(hass, device, require_device_id=False)
        if account_id and account_id not in account_ids:
            account_ids.append(account_id)

    if not account_ids:
        raise ServiceValidationError(
            "Could not resolve any valid account IDs from the selected devices."
        )

    return account_ids


def extract_ids_from_device(
    hass: HomeAssistant, ha_device_id: str, require_device_id: bool = True
):
    """Extract google_device_id and child_id from entity attributes.

    Args:
            hass: Home Assistant instance
            ha_device_id: A device id from home assistant NOT the google device id,
            require_device_id: If True, raises error if device_id not found False if you only need the child id.

    Returns:
            Tuple of (device_id, child_id) - either or both may be None

    Raises:#TODO
    """

    if not ha_device_id:
        raise ServiceValidationError("Please select a device.")

    # 2. Look up the device in the Home Assistant Device Registry
    dev_reg = dr.async_get(hass)
    device_entry = dev_reg.async_get(ha_device_id)
    if not device_entry:
        raise ServiceValidationError("Selected device not found in the registry.")

    # 3. Extract the Google device_id and child_id from the hidden identifiers
    google_device_id = None
    child_id = None
    for identifier in device_entry.identifiers:
        if identifier[0] == DOMAIN:
            _LOGGER.info(identifier)
            parts = identifier[1].split("_", 1)
            if len(parts) == 2:
                child_id, google_device_id = parts
            elif len(parts) == 1:
                child_id = parts[0]
            break
    if not child_id:
        raise ServiceValidationError(
            f"Could not extract a Family Link Child ID from device '{device_entry.name}'. "
            "Is it a valid Family Link device?"
        )

    if require_device_id and not google_device_id:
        raise ServiceValidationError(
            f"The selected device '{device_entry.name}' is an account-level device - probably a child."
            "This specific service requires you to select a physical device (e.g., a phone or tablet)."
        )
    return child_id, google_device_id


def get_google_device_ids_from_child_id(
    hass: HomeAssistant, child_id: str
) -> list[str]:
    """Extract all Google device IDs associated with a specific child ID
    from the local Home Assistant Device Registry.
    """
    dev_reg = dr.async_get(hass)
    google_device_ids = []

    for dev_entry in dev_reg.devices.values():
        for identifier in dev_entry.identifiers:
            if identifier[0] == DOMAIN:
                parts = identifier[1].split("_", 1)
                # Check if this identifier belongs to the target child and has a physical device part
                if parts[0] == child_id and len(parts) == 2:
                    google_device_ids.append(parts[1])
                    break

    return google_device_ids


def people_url(account_id: str, suffix: str) -> str:
    """Build a /people/{account_id}/... URL with a validated account ID."""
    validate_id(account_id, "account_id")
    return f"{BASE_URL}/people/{account_id}/{suffix}"


def validate_id(value: str, name: str = "ID") -> str:
    """Validate that an ID is safe for URL interpolation."""
    if not value or not re.match(r"^[a-zA-Z0-9_\-]+$", value):
        raise ValueError(f"Invalid {name}: contains disallowed characters")
    return value


def slot_id_rule_type(slot_id: str) -> int | None:
    """Decode the rule type from a base64 protobuf slot id."""
    try:
        raw = base64.urlsafe_b64decode(slot_id + "=" * (-len(slot_id) % 4))
    except (ValueError, TypeError):  # BUG FIX: Modern tuple syntax for exceptions
        return None
    # Expect field 1, varint (tag byte 0x08) as the first field.
    if len(raw) < 2 or raw[0] != 0x08:
        return None
    return raw[1]


def is_bedtime_slot_row(row: Any, day: int) -> bool:
    """Return true for a weekly BEDTIME row of `day`."""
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


def parse_schedules(data: list) -> dict:
    """Parses Google Family Link schedule configurations from the raw API response."""

    # 1. Get revisions first so we have the Rule IDs to map schedules against
    (bedtime_enabled, bedtime_rule_id, school_time_enabled, schooltime_rule_id) = (
        _extract_revisions(data)
    )

    # 2. Extract schedules using the Rule IDs we just found
    bedtime_schedule, school_time_schedule = _extract_schedules(
        data, bedtime_rule_id, schooltime_rule_id
    )

    # 3. Process overrides for today
    today_weekday = dt_util.now().isoweekday()
    today_slot_id = None

    # Grab the dynamic UUID for today's slot from the parsed schedule
    for slot in bedtime_schedule:
        if slot.get("day") == today_weekday:
            today_slot_id = slot.get("slot_id")
            break

    bedtime_enabled_today = _get_today_bedtime_override(
        data, today_slot_id, default_enabled=bedtime_enabled
    )

    _LOGGER.info(
        "Time limit rules: bedtime_enabled=%s (rule_id=%s, %d schedules), "
        "bedtime_enabled_today=%s, school_time_enabled=%s (rule_id=%s, %d schedules)",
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
        "bedtime_enabled_today": bedtime_enabled_today,
        "bedtime_schedule": bedtime_schedule,
        "school_time_schedule": school_time_schedule,
        "bedtime_rule_id": bedtime_rule_id,
        "schooltime_rule_id": schooltime_rule_id,
    }


########### PARSING SCHEDULE HELPERS #############


def _extract_schedules(
    data: list, bedtime_rule_id: str | None, schooltime_rule_id: str | None
) -> tuple[list, list]:
    """Extracts bedtime and schooltime schedule windows using parent rule IDs."""
    bedtime_schedule = []
    school_time_schedule = []

    if not data or not isinstance(data, list) or not isinstance(data[0], list):
        return bedtime_schedule, school_time_schedule

    bedtime_config = data[0]
    if len(bedtime_config) > 1 and isinstance(bedtime_config[1], list):
        for item in bedtime_config[1]:
            if not isinstance(item, list) or len(item) < 8:
                continue

            slot_id = item[0]
            day = item[1]
            state_flag = item[2]
            start_hm = item[3]
            end_hm = item[4]
            parent_rule_id = item[7]

            schedule_dict = {
                "day": day,
                "enabled": state_flag == STATE_ON,
                "start": start_hm,
                "end": end_hm,
                "state_flag": state_flag,
                "slot_id": slot_id,
            }

            # Check for Bedtime (Fallback Prefix OR matching Rule ID)
            if (
                isinstance(slot_id, str) and slot_id.startswith("CAEQ")
            ) or parent_rule_id == bedtime_rule_id:
                bedtime_schedule.append(schedule_dict)
            # Check for School Time (Fallback Prefix OR matching Rule ID)
            elif (
                isinstance(slot_id, str) and slot_id.startswith("CAMQ")
            ) or parent_rule_id == schooltime_rule_id:
                school_time_schedule.append(schedule_dict)

    return bedtime_schedule, school_time_schedule


def _extract_revisions(data: list) -> tuple[bool, str | None, bool, str | None]:
    """Scans backwards to find the current ON/OFF state and rule IDs."""
    bedtime_enabled = False
    school_time_enabled = False
    bedtime_rule_id = None
    schooltime_rule_id = None

    if not data or not isinstance(data, list):
        return False, None, False, None

    # Search backwards from the end to find the revision list
    for element in reversed(data):
        if not isinstance(element, list):
            continue

        for item in element:
            # Valid revision: ["uuid", type_flag, state_flag, [timestamp, nanos]]
            if not isinstance(item, list) or len(item) != 4:
                continue

            rule_id, type_flag, state_flag, timestamp_data = item

            # Validate field types and constraints
            if not (isinstance(rule_id, str) and len(rule_id) > 30):
                continue
            if type_flag not in (TYPE_BEDTIME, TYPE_SCHOOLTIME):
                continue
            if state_flag not in (STATE_OFF, STATE_ON):
                continue
            if not isinstance(timestamp_data, list):
                continue

            is_enabled = state_flag == STATE_ON

            if type_flag == TYPE_BEDTIME:
                bedtime_enabled = is_enabled
                bedtime_rule_id = rule_id
            elif type_flag == TYPE_SCHOOLTIME:
                school_time_enabled = is_enabled
                schooltime_rule_id = rule_id

        # If we successfully found revision items in this element, stop searching
        if bedtime_rule_id or schooltime_rule_id:
            break

    return bedtime_enabled, bedtime_rule_id, school_time_enabled, schooltime_rule_id


def _get_today_bedtime_override(
    data: list, today_slot_id: str | None, default_enabled: bool
) -> bool:
    """Finds the most recently applied per-day override (if any) for today."""
    if not isinstance(data, list):
        return default_enabled

    latest_ts = -1
    latest_action = None

    for element in data:
        if not isinstance(element, list):
            continue

        for item in element:
            # Bedtime override: [uuid, ts, 9, ..., [action, [h,m], [h,m], code_or_uuid]]
            if not isinstance(item, list) or len(item) < 3 or item[2] != OVERRIDE_TYPE:
                continue

            # Safely extract timestamp
            try:
                ts = int(item[1]) if len(item) > 1 else -1
            except (ValueError, TypeError):
                ts = -1

            # Locate the payload chunk containing the action and slot code
            for payload in item:
                if (
                    isinstance(payload, list)
                    and len(payload) == 4
                    and isinstance(payload[3], str)
                ):
                    action, _start, _end, code = payload

                    # Match against the old CAEQ day code OR the new UUID slot ID
                    if code in (today_slot_id) and action in (
                        STATE_OFF,
                        STATE_ON,
                    ):
                        if ts >= latest_ts:
                            latest_ts = ts
                            latest_action = action
                    break  # Found the payload structure, move to next item

    if latest_action is not None:
        return latest_action == STATE_ON

    return default_enabled


########### END PARSING SCHEDULE HELPERS #############


def parse_device_time_limits(device_id: str, device_data: list) -> dict[str, Any]:
    """Parses Google Family Link device time limits and current usage."""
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

    if not device_data:
        return device_info

    # 1. Parse Overrides and Used Time
    bonus_id, bonus_mins = _extract_bonus_time(device_data)
    device_info["bonus_override_id"] = bonus_id
    device_info["bonus_minutes"] = bonus_mins
    device_info["used_minutes"] = _extract_used_minutes(device_data)

    # 2. Setup loop requirements
    now = dt_util.now()
    current_day = now.isoweekday()

    # 3. Process Windows and Limits
    for idx, item in enumerate(device_data):
        if not isinstance(item, list):
            continue

        item_len = len(item)

        # Fallback Window Format (2 elements: [start_epoch, end_epoch])
        if item_len == 2:
            try:
                start_ms = int(item[0])
                end_ms = int(item[1])

                if (
                    start_ms > EPOCH_MS_HEURISTIC_THRESHOLD
                    and end_ms > EPOCH_MS_HEURISTIC_THRESHOLD
                ):
                    window_data = {"start_ms": start_ms, "end_ms": end_ms}

                    if device_info["bedtime_window"] is None:
                        device_info.update(
                            {
                                "bedtime_window": window_data,
                                "bedtime_active": True,
                                "bedtime_enabled_today": True,
                            }
                        )
                    elif device_info["schooltime_window"] is None:
                        device_info.update(
                            {
                                "schooltime_window": window_data,
                                "schooltime_active": True,
                                "schooltime_enabled_today": True,
                            }
                        )
            except (
                ValueError,
                TypeError,
            ):  # BUG FIX: Modern tuple syntax for exceptions
                pass
            continue

        # Standard Window Format Setup (6 or 8 elements)
        first_elem = item[0] if item_len > 0 else None
        if not isinstance(first_elem, str):
            continue

        is_caeq = first_elem.startswith("CAEQ")
        is_camq = first_elem.startswith("CAMQ")
        is_uuid = len(first_elem) == 36 and first_elem.count("-") == 4

        if not (is_caeq or is_camq or is_uuid):
            continue

        # Daily Limits Format (6 elements)
        if item_len == 6:
            day = item[1] if item_len > 1 else None
            state_flag = item[2] if item_len > 2 else None
            minutes = item[3] if item_len > 3 else None

            if (
                isinstance(day, int)
                and isinstance(state_flag, int)
                and isinstance(minutes, int)
            ):
                if day == current_day:
                    is_active_position = idx < ACTIVE_LIMIT_INDEX_THRESHOLD
                    is_enabled_flag = state_flag == STATE_ON

                    device_info["daily_limit_enabled"] = (
                        is_active_position and is_enabled_flag
                    )
                    device_info["daily_limit_minutes"] = minutes

        # Time Window Format (8 elements)
        elif item_len == 8:
            day = item[1] if item_len > 1 else None
            state_flag = item[2] if item_len > 2 else None
            start_time = item[3] if item_len > 3 else None
            end_time = item[4] if item_len > 4 else None

            if (
                isinstance(day, int)
                and day == current_day
                and isinstance(state_flag, int)
                and state_flag == STATE_ON
                and isinstance(start_time, list)
                and len(start_time) == 2
                and isinstance(end_time, list)
                and len(end_time) == 2
            ):
                parse_as_bedtime = is_caeq or (
                    is_uuid and device_info["bedtime_window"] is None
                )
                parse_as_schooltime = is_camq or (is_uuid and not parse_as_bedtime)

                if parse_as_bedtime or parse_as_schooltime:
                    is_active, window_data = _calculate_window_activity(
                        now, start_time, end_time
                    )

                    if parse_as_bedtime:
                        device_info.update(
                            {
                                "bedtime_window": window_data,
                                "bedtime_active": is_active,
                                "bedtime_enabled_today": True,
                            }
                        )
                    else:
                        device_info.update(
                            {
                                "schooltime_window": window_data,
                                "schooltime_active": is_active,
                                "schooltime_enabled_today": True,
                            }
                        )

    # 4. Calculate Final Allowance Totals
    if device_info["daily_limit_enabled"]:
        daily_limit_mins = device_info["daily_limit_minutes"]
        used_mins = device_info["used_minutes"]

        if daily_limit_mins > 0:
            device_info["daily_limit_remaining"] = max(0, daily_limit_mins - used_mins)

            if bonus_mins > 0:
                # Bonus REPLACES normal time when active
                device_info["total_allowed_minutes"] = bonus_mins
                device_info["remaining_minutes"] = bonus_mins
            else:
                # Normal behavior
                device_info["total_allowed_minutes"] = daily_limit_mins
                device_info["remaining_minutes"] = max(0, daily_limit_mins - used_mins)

    return device_info


########### PARSING device_time_limits HELPERS #############


def _extract_bonus_time(device_data: list) -> tuple[str | None, int]:
    """Safely extracts bonus override ID and duration in minutes."""
    if (
        not device_data
        or not isinstance(device_data[0], list)
        or len(device_data[0]) <= 13
    ):
        return None, 0

    override_data = device_data[0]
    override_type = override_data[2] if len(override_data) > 2 else None

    if override_type != OVERRIDE_TYPE_BONUS:
        return None, 0

    override_id = override_data[0]

    # Safely extract the deeply nested bonus seconds
    try:
        bonus_seconds_str = override_data[13][0][0]
        if isinstance(bonus_seconds_str, str) and bonus_seconds_str.isdigit():
            bonus_minutes = int(bonus_seconds_str) // 60
            return override_id, bonus_minutes
    except (IndexError, TypeError, ValueError):
        pass

    return override_id, 0


def _extract_used_minutes(device_data: list) -> int:
    """Extracts used daily limit time in minutes from index 20."""
    if len(device_data) > 20:
        used_ms_str = device_data[20]
        if isinstance(used_ms_str, str) and used_ms_str.isdigit():
            return int(used_ms_str) // 60_000
    return 0


def _calculate_window_activity(
    now, start_time: list, end_time: list
) -> tuple[bool, dict]:
    """Calculates if a time window is currently active and generates the epoch data."""
    start_hour, start_min = start_time[0], start_time[1]
    end_hour, end_min = end_time[0], end_time[1]

    start_dt = now.replace(hour=start_hour, minute=start_min, second=0, microsecond=0)
    end_dt = now.replace(hour=end_hour, minute=end_min, second=0, microsecond=0)

    # If end time is before start time, it crosses midnight (e.g., 20:55 -> 10:00)
    if end_hour < start_hour or (end_hour == start_hour and end_min < start_min):
        is_active = (now >= start_dt) or (now < end_dt)
    else:
        is_active = start_dt <= now < end_dt

    window_data = {
        "start_ms": int(start_dt.timestamp() * 1000),
        "end_ms": int(end_dt.timestamp() * 1000),
    }

    return is_active, window_data
