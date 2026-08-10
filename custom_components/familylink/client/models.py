from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, date
from enum import Enum
from typing import Any


class DeviceStatus(Enum):
    """Device status enumeration."""

    LOCKED = "locked"
    UNLOCKED = "unlocked"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


@dataclass
class DeviceTimeData:
    """Representation of a device's specific time allowances and active limits."""

    total_allowed_minutes: int | None = None
    used_minutes: int | None = None
    remaining_minutes: int | None = None
    daily_limit_enabled: bool = False
    bedtime_active: bool = False
    schooltime_active: bool = False


@dataclass
class Device:
    """Representation of a Family Link device."""

    id: str
    name: str
    status: DeviceStatus
    device_type: str | None = None
    last_seen: datetime | None = None
    battery_level: int | None = None
    location: dict[str, Any] | None = None
    time_data: DeviceTimeData | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Device:
        """Create Device from dictionary data."""
        status = DeviceStatus.UNKNOWN
        if "locked" in data:
            status = DeviceStatus.LOCKED if data["locked"] else DeviceStatus.UNLOCKED
        elif "status" in data:
            try:
                status = DeviceStatus(data["status"])
            except ValueError:
                status = DeviceStatus.UNKNOWN

        return cls(
            id=data["id"],
            name=data.get("name", f"Device {data['id']}"),
            status=status,
            device_type=data.get("type"),
            last_seen=data.get("last_seen"),
            battery_level=data.get("battery_level"),
            location=data.get("location"),
        )


@dataclass
class ScreenTime:
    """Representation of daily screen time usage."""

    date: date
    total_seconds: int
    formatted_time: str
    app_breakdown: dict[str, int] = field(default_factory=dict)


@dataclass
class TimeLimits:
    """Representation of overarching child time restrictions."""

    bedtime_enabled: bool = False
    bedtime_enabled_today: bool = False
    bedtime_schedule: dict[str, Any] | None = None
    school_time_enabled: bool = False
    school_time_enabled_today: bool = False
    school_time_schedule: dict[str, Any] | None = None
    daily_limit_enabled: bool = False


@dataclass
class Location:
    """Representation of the child's physical location."""

    latitude: float
    longitude: float
    place_name: str | None = None
    source_device_id: str | None = None
    source_device_name: str | None = None


@dataclass
class Child:
    """Representation of a supervised child account."""

    id: str
    name: str
    devices: list[Device] = field(default_factory=list)
    screen_time: ScreenTime | None = None
    time_limits: TimeLimits | None = None
    location: Location | None = None
    focus_mode_active: bool = False


@dataclass
class Parent:
    """Representation of a family manager or parent."""

    id: str
    name: str
    email: str | None = None


@dataclass
class FamilyStatus:
    """Representation of the entire Family Link ecosystem state."""

    parents: list[Parent] = field(default_factory=list)
    children: list[Child] = field(default_factory=list)
