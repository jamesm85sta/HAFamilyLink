"""Data classes for Google Family Link time limits and schedules.

This module defines the pure Python dataclasses used to represent the
complex, deeply nested JSON payloads returned by Google's time limit
and applied time limit API endpoints.
"""

from dataclasses import dataclass, field
from datetime import time
from typing import Any


@dataclass
class TimeWindow:
    """Represents a schedule block, storing IDs so we can identify its type later."""

    day: int
    enabled: bool
    start: time
    end: time
    slot_id: str  # The string at index 0 (CAMQ... or UUID)
    parent_rule_id: str | None  # The string at index 7 (UUID)
    last_modified: int | None = None

    def to_dict(self, include_id: bool = False) -> dict[str, Any]:
        """
        Convert the dataclass to a dictionary, optionally filtering out
        internal backend IDs for front-end consumption.
        """
        data = {
            "day": self.day,
            "enabled": self.enabled,
            "start": self.start,
            "end": self.end,
        }
        if include_id:
            data["slot_id"] = self.slot_id
            data["parent_rule_id"] = self.parent_rule_id
        return data


@dataclass
class DailyLimit:
    """Represents a daily screen time allowance."""

    id: str
    day: int  # 1-7
    enabled: bool  # True if state_flag == 2
    minutes: int  # Allowed time in minutes
    last_modified: int = 0

    def to_dict(self, include_id: bool = False) -> dict[str, Any]:
        """
        Convert the dataclass to a dictionary, optionally filtering out
        internal backend IDs for front-end consumption.
        """
        data = {
            "day": self.day,
            "enabled": self.enabled,
            "minutes": self.minutes,
        }
        if include_id:
            data["id"] = self.id
        return data


@dataclass
class DeviceData:
    """The safely extracted data for a single device."""

    device_id: str | None = None
    is_locked: bool = False
    is_bonus_active: bool = False
    bonus_seconds: int = 0
    used_msec: int = 0
    # Store all found limits and windows across the whole payload
    daily_limits: list[DailyLimit] = field(default_factory=list)
    time_windows: list[TimeWindow] = field(default_factory=list)


@dataclass
class AppliedTimeLimitsData:
    """The root payload for the appliedTimeLimits endpoint (from async_get_applied_time_limits)."""

    devices: dict[str, DeviceData] = field(default_factory=dict)


@dataclass
class ActiveBonus:
    """Represents an active bonus grant (from async_resolve_active_bonus)."""

    override_id: str
    timestamp_ms: int
    bonus_seconds: float
    remaining_time: list[int] | None  # [mins, secs] if active
    is_active: bool

    def to_dict(self, include_all: bool = False) -> dict[str, Any]:
        """
        Convert the dataclass to a dictionary, optionally filtering out
        internal backend IDs for front-end consumption.
        """
        data = {
            "bonus_seconds": self.bonus_seconds,
            "remaining_time": self.remaining_time,
            "is_active": self.is_active,
        }
        if include_all:
            data["override_id"] = self.override_id
            data["timestamp_ms"] = self.timestamp_ms
        return data


@dataclass
class OverrideEvent:
    """A raw override event (Lock, Bonus, Daily Limit, or Schedule)."""

    override_id: str
    applied_epoch_ms: int
    override_type: int  # 1 (Lock), 8 (Daily Limit), 9 (Schedule), 10 (Bonus)
    device_id: str

    payload: list[Any] | None = None  # raw payload for debugging

    # parsed payload details (will be None if not applicable to the type)
    state_flag: int | None = None  # e.g., 1 or 2
    day_id: str | None = None  # The day schedule/limit UUID
    duration: int | None = None  # Minutes (for type 8) or Seconds (for type 10)
    start_time: time | None = None  # [H, M] for type 9
    end_time: time | None = None  # [H, M] for type 9


@dataclass
class TimeLimitData:
    """Represents the complete weekly schedule and time limit configuration for an account.

    This acts as the root payload object for the `timeLimit` endpoint, containing
    global toggles, rule IDs, permanent weekly schedules, and active overrides.
    """

    # --- Top-Level Toggles & Rules (from _extract_revisions / parse_schedules) ---
    bedtime_enabled: bool = False
    school_time_enabled: bool = False
    daily_limits_enabled: bool = False
    bedtime_rule_id: str | None = None
    schooltime_rule_id: str | None = None
    always_allow_downtime: bool | None = False
    always_allow_schooltime: bool | None = False

    # --- Schedules (from _extract_schedules) ---
    bedtime_schedule: list[TimeWindow] = field(default_factory=list)
    school_time_schedule: list[TimeWindow] = field(default_factory=list)
    daily_limits_schedule: list[DailyLimit] = field(default_factory=list)

    overrides: list[OverrideEvent] = field(default_factory=list)
