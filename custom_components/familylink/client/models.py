"""Data models and data classes representing the Google Family Link ecosystem state."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum, IntEnum
from typing import Any, Protocol

from .schedule_data_classes import (
    ActiveBonus,
    DailyLimit,
    TimeWindow,
)


class HTTPClientProtocol(Protocol):
    """Defines the minimal interface the client library requires for networking."""

    async def async_request(
        self,
        method: str,
        url: str,
        data: Any = None,
        params: dict[str, Any] | None = None,
        allow_404: bool = False,
    ) -> Any:
        """A HTTP request function.
        method: HTTP request GET,PUT,POST,DELETE
        url: HTTP request url
        data: HTTP request payload
        params: HTTP request header parameters"""


@dataclass
class FamilyLinkTarget:
    """Represents a resolved Google target for API actions."""

    account_id: str
    device_id: str | None = None  # None if the action is account-level (e.g. Bedtime)


@dataclass
class LocationData:
    """Represents parsed location and device status data for a supervised child."""

    latitude: float | None = None
    longitude: float | None = None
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
    model: str | None = None
    last_activity_time_millis: int | None = None
    capabilities: list[str] = field(default_factory=list)
    ###################
    is_locked: bool = False
    active_bonus: ActiveBonus | None = None
    bonus_seconds: int = 0
    used_msec: int = 0
    # Store all found limits and windows across the whole payload
    daily_limit: DailyLimit | None = None
    bedtime: list[TimeWindow] | None = field(default_factory=list)
    schooltime: list[TimeWindow] = field(default_factory=list)
    screen_time_reports: dict[str, ScreenTimeReport] = field(default_factory=dict)
    ###############
    location: Location | None = None
    last_seen: str | None = None
    battery_level: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Device:
        """Create Device from dictionary data."""
        return cls(
            id=data["id"],
            name=data.get("name", f"Device {data['id']}"),
            last_seen=data.get("last_seen"),
            battery_level=data.get("battery_level"),
            location=data.get("location"),
        )


class ApprovalStatus(IntEnum):
    """Status enumeration for app purchase and download approval requests."""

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
            # and self.transaction_id is not None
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
    """Representation of daily aggregate screen time and per-app usage breakdown."""

    total_seconds: float = 0.0
    app_breakdown: dict[str, float] = field(default_factory=dict)


@dataclass
class ScreenTimeReport:
    """Representation of an aggregated screen time report over a specified date range."""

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
    daily_limit_enabled_today: bool = False  # TODO:not wired in???


@dataclass
class Location:
    """Representation of the child's physical location."""

    latitude: float
    longitude: float
    place_name: str | None = None
    source_device_id: str | None = None
    source_device_name: str | None = None
    timestamp: str | None = None


@dataclass
class Child:
    """Representation of a supervised child account."""

    id: str | None = None
    name: str | None = None
    role: str | None = None
    email: str | None = None
    first_name: str | None = None
    family_name: str | None = None
    gender: str | None = None
    profile_image_url: str | None = None
    birthday: date | None = None
    ################################
    school_time_enabled: bool = False
    school_time_schedule: list[TimeWindow] | None = field(default_factory=list)

    bedtime_enabled: bool = False
    bedtime_schedule: list[TimeWindow] | None = None

    daily_limits_enabled: bool = False
    daily_limits_schedule: list[DailyLimit] = field(default_factory=list)

    always_allow_downtime: bool | None = False
    always_allow_schooltime: bool | None = False
    ##################################
    apps: list[App] = field(default_factory=list)
    ###########################
    screen_time_reports: dict[str, ScreenTimeReport] = field(default_factory=dict)
    devices: dict[str, Device] = field(default_factory=dict)
    location: Location | None = None
    ####################################
    focus_mode_active: bool = False


@dataclass
class Adult:
    """Representation of a family manager or parent."""

    id: str | None = None
    role: str | None = None
    name: str | None = None
    email: str | None = None
    first_name: str | None = None
    family_name: str | None = None
    gender: str | None = None
    profile_image_url: str | None = None


@dataclass
class Family:
    """Representation of the entire Family Link ecosystem state."""

    adults: dict[str, Adult] = field(default_factory=dict)
    children: dict[str, Child] = field(default_factory=dict)


@dataclass
class FamilyStatus:
    family: Family | None = None
    notifications: list[FamilyNotification] = field(default_factory=list)


@dataclass
class AppsAndUsage:
    """Combined data class for the Apps,devices and usage endpoint."""

    apps: dict[str, App] = field(default_factory=dict)
    device_info: dict[str, DeviceInfo] = field(default_factory=dict)
    app_usage: list[AppUsage] = field(default_factory=list)

    @property
    def _title_to_package_map(self) -> dict[str, str]:
        """Internal property providing a lowercase app title to package name mapping."""
        return {app.title.lower(): pkg for pkg, app in self.apps.items() if app.title}

    def get_package_by_title(self, title: str) -> str | None:
        """Find a package name instantly via O(1) dictionary lookup."""
        return self._title_to_package_map.get(title.lower())

    def get_title_by_package(self, package_name: str) -> str | None:
        """Find an app title by its package name."""
        app = self.apps.get(package_name)
        return app.title if app else None


@dataclass
class App:
    """Representation of an installed application and its supervision configuration."""

    package_name: str | None = None
    title: str | None = None
    short_name: str | None = None
    icon_url: str | None = None
    supervision_setting: dict[str, Any] = field(default_factory=dict)
    supervision_capabilities: list[str] = field(default_factory=list)
    no_ads: str | None = None
    device_ids: list[str] | None = None
    in_app_purchases: bool | None = None

    @property
    def is_blocked(self) -> bool:
        """Return True if the app is blocked/hidden."""
        return self.supervision_setting.get("hidden", False)

    @property
    def is_always_allowed(self) -> bool:
        """Return True if the app is configured to always allow."""
        always_allow_info = self.supervision_setting.get("alwaysAllowedAppInfo") or {}
        return (
            always_allow_info.get("alwaysAllowedState") == "alwaysAllowedStateEnabled"
        )

    @property
    def has_daily_limit(self) -> bool:
        """Return True if a daily time limit is enabled for this app."""
        usage_limit = self.supervision_setting.get("usageLimit") or {}
        return usage_limit.get("enabled", False)

    @property
    def daily_limit(self) -> int | None:
        """Return True if a daily time limit is enabled for this app."""
        usage_limit = self.supervision_setting.get("usageLimit") or {}
        return usage_limit.get("dailyUsageLimitMins", None)


@dataclass
class AppUsage:
    """Representation of daily app usage metrics for a specific package and device."""

    app_name: str | None = None
    short_name: str | None = None
    package: str | None = None
    device_id: str | None = None
    device: str | None = None
    time_spent_seconds: int | None = None
    year: int | None = None
    month: int | None = None
    day: int | None = None


@dataclass
class DeviceInfo:
    """Representation of device metadata, last activity time, and hardware capabilities."""

    device_id: str | None = None
    model: str | None = None
    name: str | None = None
    last_activity_time_millis: int | None = None
    capabilities: list[str] = field(default_factory=list)
