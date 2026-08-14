"""Data models and data classes representing the Google Family Link ecosystem state[cite: 2]."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum, IntEnum
from typing import Any, Protocol


class HTTPClientProtocol(Protocol):
    """Defines the minimal interface the client library requires for networking."""

    async def async_request(
        self,
        method: str,
        url: str,
        data: Any = None,
        params: dict[str, Any] | None = None,
    ) -> Any: ...


@dataclass
class FamilyLinkTarget:
    """Represents a resolved Google target for API actions."""

    account_id: str
    device_id: str | None = None  # None if the action is account-level (e.g. Bedtime)


@dataclass
class LocationData:
    """Represents parsed location and device status data for a supervised child."""

    latitude: float
    longitude: float
    accuracy: int | None = None
    timestamp: int | None = None  # epoch milliseconds
    timestamp_iso: str | None = None
    place_id: str | None = None
    place_name: str | None = None
    place_address: str | None = None
    source_device_id: str | None = None
    battery_level: int | None = None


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


###############REMOVE
@dataclass
class ScreenTime:
    """Representation of daily screen time usage."""

    date: date
    total_seconds: int
    formatted_time: str
    app_breakdown: dict[str, int] = field(default_factory=dict)


########################################


class ApprovalStatus(IntEnum):
    PENDING = 2
    APPROVED = 3
    DENIED = 4
    UNKNOWN = 99


@dataclass
class AppApprovalDetails:
    """Rich metadata for an app approval request from playApprovals."""

    transaction_id: str
    child_id: str
    device_mud_id: str | None
    status: ApprovalStatus
    title: str
    full_desc: str
    package_name: str
    developer_name: str
    category: str
    pegi_rating: str | None
    pegi_reason: str | None
    contains_ads: bool
    has_in_app_purchases: bool
    iap_price_range: str | None
    star_rating: float | None
    download_count: str | None
    icon_url: str | None
    privacy_policy_url: str | None
    permissions: list[dict[str, str]]  # Name, Description, Icon


class NotificationType(IntEnum):
    """Notification event types from Family Link."""

    PENDING_APPROVAL = 1
    INFO_ALERT = 2
    UNKNOWN = 99


@dataclass
class FamilyNotification:
    """Represents a parsed notification event from Family Link."""

    notification_id: str  # The 128-char or 16-char hash
    child_id: str
    notification_type: NotificationType
    title: str  # Cleaned string (e.g. "TikTok: Videos, Music & LIVE")
    subtitle: str | None  # Cleaned string (e.g. "App • Free")
    timestamp: datetime
    icon_url: str | None = None
    transaction_id: str | None = None  # Only present for PENDING_APPROVAL
    approval_details: AppApprovalDetails | None = None  # Appended when available

    @property
    def is_pending_approval(self) -> bool:
        """Check if this notification requires parent approval."""
        return (
            self.notification_type == NotificationType.PENDING_APPROVAL
            and self.transaction_id is not None
        )

    @property
    def package_name(self) -> str | None:
        """Extract the Android package name from the transaction ID if present.

        Example transaction_id: '3-1-com.zhiliaoapp.musically-1786460957897'
        Returns: 'com.zhiliaoapp.musically'
        """
        if not self.transaction_id:
            return None

        # Regex matches the package name between '3-1-' and the trailing timestamp
        match = re.search(r"^3-1-(.+)-\d+$", self.transaction_id)
        if match:
            return match.group(1)
        return None


@dataclass
class DailyUsage:
    total_seconds: float = 0.0
    app_breakdown: dict[str, float] = field(default_factory=dict)


@dataclass
class ScreenTimeReport:
    start_date: date
    end_date: date
    total_seconds: float = 0.0
    app_breakdown: dict[str, float] = field(default_factory=dict)
    daily_data: dict[date, DailyUsage] = field(default_factory=dict)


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
