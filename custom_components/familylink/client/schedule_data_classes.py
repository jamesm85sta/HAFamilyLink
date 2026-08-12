from dataclasses import dataclass, field
from typing import Any


@dataclass
class TimeWindow:
    """Represents a schedule block, storing IDs so we can identify its type later."""

    day: int
    enabled: bool
    start: list[int]
    end: list[int]
    slot_id: str  # The string at index 0 (CAMQ... or UUID)
    parent_rule_id: str | None  # The string at index 7 (UUID)


@dataclass
class DailyLimit:
    """Represents a daily screen time allowance."""

    day: int  # 1-7
    enabled: bool  # True if state_flag == 2
    minutes: int  # Allowed time in minutes


@dataclass
class DeviceData:
    """The safely extracted data for a single device."""

    device_id: str | None = None
    is_locked: bool = False
    bonus_seconds: int = 0
    used_msec: int = 0

    # Store all found limits and windows across the whole payload
    daily_limits: list[DailyLimit] = field(default_factory=list)
    time_windows: list[TimeWindow] = field(default_factory=list)


@dataclass
class AppliedTimeLimitsData:
    """The root payload for the appliedTimeLimits endpoint (from async_get_applied_time_limits)."""

    devices: list[DeviceData] = field(default_factory=list)
    bedtime_enabled_today: bool = False
    schooltime_enabled_today: bool = False


@dataclass
class ActiveBonus:
    """Represents an active bonus grant (from async_resolve_active_bonus)."""

    override_id: str  #
    timestamp_ms: str  #
    bonus_seconds: float  #
    nanos: int  #
    remaining_time: list[int] | None  # [mins, secs] if active
    is_active: bool


@dataclass
class ScheduleSlot:
    """Represents a single block of scheduled time (from _extract_schedules)."""

    day: int  # e.g., 1-7
    enabled: bool  # State flag == STATE_ON
    start: list[int]  # [hour, minute]
    end: list[int]  # [hour, minute]
    state_flag: int  # The raw state flag
    slot_id: str  # The CAEQ/CAMQ or UUID string


@dataclass
class TimeLimitData:
    """The root payload for the timeLimit endpoint."""

    # --- Top-Level Toggles & Rules (from _extract_revisions / parse_schedules) ---
    bedtime_enabled: bool = False
    school_time_enabled: bool = False
    bedtime_rule_id: str | None = None
    schooltime_rule_id: str | None = None
    always_allow_downtime: bool = False
    always_allow_schooltime: bool = False
    bedtime_enabled_today: bool = False

    # --- Schedules (from _extract_schedules) ---
    bedtime_schedule: list[ScheduleSlot] = field(default_factory=list)
    school_time_schedule: list[ScheduleSlot] = field(default_factory=list)  #

    # --- Slot & UUID Mappings (from get_schooltime_slot_ids / get_daily_limit_uuids) ---
    # Maps day of week (1-7) to a list of slot IDs
    schooltime_slot_ids: dict[int, list[str]] = field(default_factory=dict)
    # Maps day of week (1-7) to a daily limit UUID
    daily_limit_uuids: dict[int, str] = field(default_factory=dict)

    # --- Active Overrides (from async_resolve_active_bonus / async_resolve_school_time_override) ---
    # Maps device_id to its active bonus (if any)
    active_bonuses: dict[str, ActiveBonus] = field(
        default_factory=dict
    )  # Derived from device_id inputs
    # The active school time override ID (if any)
    school_time_override_id: str | None = None
