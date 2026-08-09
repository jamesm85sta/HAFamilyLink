"""Sensor platform for Google Family Link integration."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_ENABLE_LOCATION_TRACKING, DOMAIN, LOGGER_NAME
from .coordinator import FamilyLinkDataUpdateCoordinator
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity

_LOGGER = logging.getLogger(LOGGER_NAME)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Family Link sensor entities from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    # Check if data is available (should be after async_config_entry_first_refresh)
    if not coordinator.data or "children_data" not in coordinator.data:
        _LOGGER.error(
            "No children data in coordinator after first refresh — "
            "sensors will NOT be created. "
            "coordinator.data keys: %s",
            list(coordinator.data.keys()) if coordinator.data else None,
        )
        return

    # Create sensor entities for each child and their devices
    for child_data in coordinator.data.get("children_data", []):
        child_id = child_data["child_id"]
        child_name = child_data["child_name"]

        _LOGGER.debug("Creating sensors for %s", child_name)

        # Original sensors (apps, screen time, etc.)
        entities.append(
            FamilyLinkScreenTimeSensor(coordinator, "total", child_id, child_name)
        )
        entities.append(
            FamilyLinkScreenTimeFormattedSensor(coordinator, child_id, child_name)
        )
        entities.append(FamilyLinkAppCountSensor(coordinator, child_id, child_name))
        entities.append(FamilyLinkBlockedAppsSensor(coordinator, child_id, child_name))
        entities.append(
            FamilyLinkAppsWithLimitsSensor(coordinator, child_id, child_name)
        )
        entities.append(
            FamilyLinkAppsWithoutLimitsSensor(coordinator, child_id, child_name)
        )
        entities.append(
            FamilyLinkAlwaysAllowedAppsSensor(coordinator, child_id, child_name)
        )

        # Top apps sensors (top 10)
        for i in range(1, 11):
            entities.append(
                FamilyLinkTopAppSensor(coordinator, i, child_id, child_name)
            )

        # Device sensors
        entities.append(FamilyLinkDeviceCountSensor(coordinator, child_id, child_name))
        entities.append(FamilyLinkChildInfoSensor(coordinator, child_id, child_name))

        # Battery sensor (only if location tracking is enabled, as battery comes from location data)
        if entry.options.get(
            CONF_ENABLE_LOCATION_TRACKING,
            entry.data.get(CONF_ENABLE_LOCATION_TRACKING, False),
        ):
            entities.append(
                FamilyLinkBatteryLevelSensor(coordinator, child_id, child_name)
            )

        # Create device sensors for each device (4 sensors per device)
        for device in child_data.get("devices", []):
            entities.append(
                ScreenTimeRemainingSensor(coordinator, device, child_id, child_name)
            )
            entities.append(
                NextRestrictionSensor(coordinator, device, child_id, child_name)
            )
            entities.append(
                DailyLimitDeviceSensor(coordinator, device, child_id, child_name)
            )
            entities.append(
                ActiveBonusSensor(coordinator, device, child_id, child_name)
            )

    _LOGGER.debug("Created %d total sensor entities", len(entities))
    async_add_entities(entities, update_before_add=True)


class ScreenTimeRemainingSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing remaining screen time for a device."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child_id, child_name)

        self._attr_name = f"{self._device_name} Screen Time Remaining"
        self._attr_unique_id = (
            f"{DOMAIN}_{child_id}_{self._device_id}_screen_time_remaining"
        )
        self._attr_icon = "mdi:clock-time-four-outline"
        self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        self._attr_device_class = SensorDeviceClass.DURATION
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        """Return remaining screen time in minutes."""
        devices_time_data = self._get_device_time_data()
        return (
            devices_time_data.get("remaining_minutes", 0) if devices_time_data else None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})
        time_data = self._get_device_time_data() or {}

        attributes["total_allowed_minutes"] = time_data.get("total_allowed_minutes", 0)
        attributes["used_minutes"] = time_data.get("used_minutes", 0)
        attributes["daily_limit_enabled"] = time_data.get("daily_limit_enabled", False)
        attributes["daily_limit_minutes"] = time_data.get("daily_limit_minutes", 0)

        # Calculate percentage used
        total = time_data.get("total_allowed_minutes", 0)
        used = time_data.get("used_minutes", 0)
        attributes["percentage_used"] = (
            round((used / total) * 100, 1) if total > 0 else 0
        )
        return attributes


class NextRestrictionSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing the next upcoming time restriction."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child_id, child_name)
        self._attr_name = f"{self._device_name} Next Restriction"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_{self._device_id}_next_restriction"
        self._attr_icon = "mdi:clock-alert-outline"

    def _calculate_time_until(self, target_ms: int) -> str | None:
        """Calculate human-readable time until target timestamp."""
        now_ms = int(datetime.now().timestamp() * 1000)
        diff_ms = target_ms - now_ms

        if diff_ms <= 0:
            return "Active now"

        diff_seconds = diff_ms // 1000
        hours = diff_seconds // 3600
        minutes = (diff_seconds % 3600) // 60

        if hours > 0:
            return f"in {hours}h{minutes:02d}"
        else:
            return f"in {minutes}min"

    @property
    def native_value(self) -> str | None:
        """Return description of next restriction."""
        time_data = self._get_device_time_data() or {}

        # Check if bedtime is active
        if time_data.get("bedtime_active"):
            bedtime_window = time_data.get("bedtime_window")
            if bedtime_window:
                end_ms = bedtime_window.get("end_ms")
                if end_ms:
                    return f"Bedtime (ends {self._calculate_time_until(end_ms)})"

        # Check if school time is active
        if time_data.get("schooltime_active"):
            schooltime_window = time_data.get("schooltime_window")
            if schooltime_window:
                end_ms = schooltime_window.get("end_ms")
                if end_ms:
                    return f"School time (ends {self._calculate_time_until(end_ms)})"

        # Check upcoming bedtime
        bedtime_window = time_data.get("bedtime_window")
        if bedtime_window:
            start_ms = bedtime_window.get("start_ms")
            if start_ms:
                time_until = self._calculate_time_until(start_ms)
                if time_until and time_until != "Active now":
                    return f"Bedtime {time_until}"

        # Check upcoming school time
        schooltime_window = time_data.get("schooltime_window")
        if schooltime_window:
            start_ms = schooltime_window.get("start_ms")
            if start_ms:
                time_until = self._calculate_time_until(start_ms)
                if time_until and time_until != "Active now":
                    return f"School time {time_until}"

        # Check if daily limit is about to be reached
        remaining = time_data.get("remaining_minutes", 0)
        if time_data.get("daily_limit_enabled") and remaining > 0 and remaining <= 30:
            return f"Daily limit {remaining}min remaining"

        return "No restrictions"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        time_data = self._get_device_time_data() or {}

        attributes["bedtime_active"] = time_data.get("bedtime_active", False)
        attributes["schooltime_active"] = time_data.get("schooltime_active", False)

        # Add window details if available
        bedtime_window = time_data.get("bedtime_window")
        if bedtime_window:
            start_ms = bedtime_window.get("start_ms")
            end_ms = bedtime_window.get("end_ms")
            if start_ms:
                try:
                    attributes["bedtime_start"] = datetime.fromtimestamp(
                        start_ms / 1000
                    ).isoformat()
                except (ValueError, OSError):
                    pass
            if end_ms:
                try:
                    attributes["bedtime_end"] = datetime.fromtimestamp(
                        end_ms / 1000
                    ).isoformat()
                except (ValueError, OSError):
                    pass

        schooltime_window = time_data.get("schooltime_window")
        if schooltime_window:
            start_ms = schooltime_window.get("start_ms")
            end_ms = schooltime_window.get("end_ms")
            if start_ms:
                try:
                    attributes["schooltime_start"] = datetime.fromtimestamp(
                        start_ms / 1000
                    ).isoformat()
                except (ValueError, OSError):
                    pass
            if end_ms:
                try:
                    attributes["schooltime_end"] = datetime.fromtimestamp(
                        end_ms / 1000
                    ).isoformat()
                except (ValueError, OSError):
                    pass
        return attributes


class FamilyLinkScreenTimeSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for daily screen time in minutes."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:timer-outline"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        sensor_type: str,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, child_id, child_name)
        self._sensor_type = sensor_type
        self._attr_name = f"{child_name} Daily Screen Time"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_screen_time_{sensor_type}"

    @property
    def native_value(self) -> float | None:
        """Return the state of the sensor in minutes."""
        child_data = self._get_child_data()
        if not child_data or "screen_time" not in child_data:
            return None

        screen_time = child_data["screen_time"]
        if not screen_time:
            return None

        # Convert seconds to minutes (rounded to 1 decimal place)
        total_seconds = screen_time.get("total_seconds", 0)
        return round(total_seconds / 60, 1)

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "screen_time" in child_data
            and child_data["screen_time"] is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "screen_time" not in child_data:
            return attributes

        screen_time = child_data["screen_time"]
        if not screen_time:
            return attributes

        attributes["total_seconds"] = screen_time.get("total_seconds", 0)
        attributes["formatted_time"] = screen_time.get("formatted", "00:00:00")
        attributes["hours"] = screen_time.get("hours", 0)
        attributes["minutes"] = screen_time.get("minutes", 0)
        attributes["seconds"] = screen_time.get("seconds", 0)
        attributes["date"] = str(screen_time.get("date", datetime.now().date()))
        attributes["app_count"] = len(screen_time.get("app_breakdown", {}))

        # Add all apps by usage (dynamically truncated to fit HA's 16KB limit)
        app_breakdown = screen_time.get("app_breakdown", {})
        if app_breakdown:
            # Build package-to-name lookup from apps data
            app_names: dict[str, str] = {}
            for app in child_data.get("apps", []):
                pkg = app.get("packageName", "")
                if pkg:
                    app_names[pkg] = app.get("title", pkg)

            sorted_apps = sorted(
                app_breakdown.items(), key=lambda x: x[1], reverse=True
            )

            app_list = []
            for package, seconds in sorted_apps:
                hours = int(seconds // 3600)
                mins = int((seconds % 3600) // 60)
                secs = int(seconds % 60)
                app_list.append(
                    {
                        "name": app_names.get(package, package),
                        "package": package,
                        "time": f"{hours:02d}:{mins:02d}:{secs:02d}",
                        "minutes": round(seconds / 60, 1),
                    }
                )

            truncated_apps, was_truncated = _truncate_app_list(app_list, attributes)
            attributes["apps"] = truncated_apps
            if was_truncated:
                attributes["truncated"] = True
        return attributes


class FamilyLinkScreenTimeFormattedSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for daily screen time in formatted HH:MM:SS."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._attr_name = f"{child_name} Screen Time Formatted"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_screen_time_formatted"
        self._attr_icon = "mdi:clock-time-eight-outline"

    @property
    def native_value(self) -> str | None:
        """Return the state of the sensor as formatted time."""
        child_data = self._get_child_data()
        if not child_data or "screen_time" not in child_data:
            return None

        screen_time = child_data["screen_time"]
        if not screen_time:
            return None

        return screen_time.get("formatted", "00:00:00")

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "screen_time" in child_data
            and child_data["screen_time"] is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "screen_time" not in child_data:
            return attributes

        screen_time = child_data["screen_time"]
        if not screen_time:
            return attributes

        attributes["total_seconds"] = screen_time.get("total_seconds", 0)
        attributes["total_minutes"] = round(screen_time.get("total_seconds", 0) / 60, 1)
        attributes["hours"] = screen_time.get("hours", 0)
        attributes["minutes"] = screen_time.get("minutes", 0)
        attributes["seconds"] = screen_time.get("seconds", 0)
        attributes["date"] = str(screen_time.get("date", datetime.now().date()))
        return attributes


class FamilyLinkAppCountSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for total number of installed apps."""

    _attr_icon = "mdi:apps"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, child_id, child_name)

        self._attr_name = f"{child_name} Installed Apps"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_app_count"

    @property
    def native_value(self) -> int | None:
        """Return the number of installed apps."""
        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return None
        return len(child_data["apps"])

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "apps" in child_data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""

        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return attributes

        apps = child_data["apps"]
        blocked = sum(
            1 for app in apps if app.get("supervisionSetting", {}).get("hidden", False)
        )
        with_limits = sum(
            1 for app in apps if app.get("supervisionSetting", {}).get("usageLimit")
        )
        always_allowed = sum(
            1
            for app in apps
            if app.get("supervisionSetting", {}).get("alwaysAllowedAppInfo")
        )

        attributes["total_apps"] = len(apps)
        attributes["blocked_apps"] = blocked
        attributes["apps_with_time_limits"] = with_limits
        attributes["always_allowed_apps"] = always_allowed
        return attributes


MAX_ATTR_SIZE = 15000  # Stay under HA's 16KB state_attributes limit


def _truncate_app_list(apps: list[dict], base_attrs: dict) -> tuple[list[dict], bool]:
    """Dynamically truncate app list to fit within HA attribute size limit.

    Returns (truncated_list, was_truncated).
    """
    base_size = len(json.dumps(base_attrs, ensure_ascii=False).encode("utf-8"))
    budget = MAX_ATTR_SIZE - base_size

    if len(json.dumps(apps, ensure_ascii=False).encode("utf-8")) <= budget:
        return apps, False

    # Binary search for max number of apps that fit
    lo, hi = 0, len(apps)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(json.dumps(apps[:mid], ensure_ascii=False).encode("utf-8")) <= budget:
            lo = mid
        else:
            hi = mid - 1

    return apps[:lo], True


class FamilyLinkBlockedAppsSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for blocked/hidden apps."""

    _attr_icon = "mdi:block-helper"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, child_id, child_name)
        self._attr_name = f"{child_name} Blocked Apps"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_blocked_apps"

    @property
    def native_value(self) -> int:
        """Return the number of blocked apps."""
        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return 0

        apps = child_data["apps"]
        return sum(
            1 for app in apps if app.get("supervisionSetting", {}).get("hidden", False)
        )

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "apps" in child_data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})
        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return attributes

        apps = child_data["apps"]
        blocked_apps = [
            {
                "name": app.get("title", "Unknown"),
                "package": app.get("packageName", ""),
            }
            for app in apps
            if app.get("supervisionSetting", {}).get("hidden", False)
        ]

        attributes["apps"], attributes["truncated"] = _truncate_app_list(
            blocked_apps, attributes
        )
        return attributes


class FamilyLinkAppsWithLimitsSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for apps with time limits."""

    _attr_icon = "mdi:timer-sand"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._attr_name = f"{child_name} Apps with Time Limits"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_apps_with_limits"

    @property
    def native_value(self) -> int:
        """Return the number of apps with time limits."""
        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return 0

        apps = child_data["apps"]
        return sum(
            1 for app in apps if app.get("supervisionSetting", {}).get("usageLimit")
        )

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "apps" in child_data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return attributes

        apps = child_data["apps"]
        apps_with_limits = []

        for app in apps:
            usage_limit = app.get("supervisionSetting", {}).get("usageLimit")
            if usage_limit:
                apps_with_limits.append(
                    {
                        "name": app.get("title", "Unknown"),
                        "package": app.get("packageName", ""),
                        "limit_minutes": usage_limit.get("dailyUsageLimitMins", 0),
                        "enabled": usage_limit.get("enabled", False),
                    }
                )

        attributes["apps"], attributes["truncated"] = _truncate_app_list(
            apps_with_limits, attributes
        )
        return attributes


class FamilyLinkAppsWithoutLimitsSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for apps that are neither blocked nor time-limited."""

    _attr_icon = "mdi:lock-open-outline"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._attr_name = f"{child_name} Apps Without Limits"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_apps_without_limits"

    def _get_apps_without_limits(self) -> list[dict]:
        """Return list of apps that follow device limits (not blocked, no app limit, not always-allowed)."""
        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return []

        result = []
        for app in child_data["apps"]:
            supervision = app.get("supervisionSetting", {})
            if supervision.get("hidden", False):
                continue
            if supervision.get("usageLimit"):
                continue
            if supervision.get("alwaysAllowedAppInfo"):
                continue
            result.append(
                {
                    "name": app.get("title", "Unknown"),
                    "package": app.get("packageName", ""),
                }
            )
        return result

    @property
    def native_value(self) -> int:
        """Return the number of apps without limits."""
        return len(self._get_apps_without_limits())

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "apps" in child_data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""

        attributes = dict(super().extra_state_attributes or {})

        apps_without_limits = self._get_apps_without_limits()

        if not apps_without_limits:
            return attributes

        attributes["apps"], attributes["truncated"] = _truncate_app_list(
            apps_without_limits, attributes
        )
        return attributes


class FamilyLinkAlwaysAllowedAppsSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for always-allowed apps (bypass all device limits)."""

    _attr_icon = "mdi:shield-star-outline"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._attr_name = f"{child_name} Always Allowed Apps"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_always_allowed_apps"

    def _get_always_allowed_apps(self) -> list[dict]:
        """Return list of apps that bypass all device limits."""
        child_data = self._get_child_data()
        if not child_data or "apps" not in child_data:
            return []

        result = []
        for app in child_data["apps"]:
            supervision = app.get("supervisionSetting", {})
            if supervision.get("alwaysAllowedAppInfo"):
                result.append(
                    {
                        "name": app.get("title", "Unknown"),
                        "package": app.get("packageName", ""),
                    }
                )
        return result

    @property
    def native_value(self) -> int:
        """Return the number of always-allowed apps."""
        return len(self._get_always_allowed_apps())

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "apps" in child_data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})
        always_allowed_apps = self._get_always_allowed_apps()

        if not always_allowed_apps:
            return attributes

        attributes["apps"], attributes["truncated"] = _truncate_app_list(
            always_allowed_apps, attributes
        )
        return attributes


class FamilyLinkTopAppSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for individual top app usage."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:star"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        rank: int,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._rank = rank
        self._attr_name = f"{child_name} Top App #{rank}"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_top_app_{rank}"

    @property
    def native_value(self) -> float | None:
        """Return usage time in minutes for this top app."""
        child_data = self._get_child_data()
        if not child_data or "screen_time" not in child_data:
            return None

        screen_time = child_data["screen_time"]
        if not screen_time:
            return None

        app_breakdown = screen_time.get("app_breakdown", {})
        if not app_breakdown:
            return None

        # Sort apps by usage
        sorted_apps = sorted(app_breakdown.items(), key=lambda x: x[1], reverse=True)

        # Check if this rank exists
        if len(sorted_apps) < self._rank:
            return None

        # Return usage in minutes
        _, seconds = sorted_apps[self._rank - 1]
        return round(seconds / 60, 1)

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        if not (
            self.coordinator.last_update_success
            and child_data is not None
            and "screen_time" in child_data
        ):
            return False

        screen_time = child_data["screen_time"]
        if not screen_time:
            return False

        app_breakdown = screen_time.get("app_breakdown", {})
        return len(app_breakdown) >= self._rank

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""

        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "screen_time" not in child_data:
            return attributes

        screen_time = child_data["screen_time"]
        if not screen_time:
            return attributes

        app_breakdown = screen_time.get("app_breakdown", {})
        if not app_breakdown or len(app_breakdown) < self._rank:
            return attributes

        sorted_apps = sorted(app_breakdown.items(), key=lambda x: x[1], reverse=True)
        package, seconds = sorted_apps[self._rank - 1]

        # Find app details
        app_name = package
        apps = child_data.get("apps", [])
        for app in apps:
            if app.get("packageName") == package:
                app_name = app.get("title", package)
                break

        hours = int(seconds // 3600)
        mins = int((seconds % 3600) // 60)
        secs = int(seconds % 60)

        attributes["rank"] = self._rank
        attributes["app_name"] = app_name
        attributes["package_name"] = package
        attributes["total_seconds"] = seconds
        attributes["formatted_time"] = f"{hours:02d}:{mins:02d}:{secs:02d}"
        attributes["hours"] = hours
        attributes["minutes"] = mins
        return attributes


class FamilyLinkDeviceCountSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for number of devices."""

    _attr_icon = "mdi:devices"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._attr_name = f"{child_name} Device Count"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_device_count"

    @property
    def native_value(self) -> int:
        """Return the number of devices."""
        child_data = self._get_child_data()
        if not child_data or "devices" not in child_data:
            return 0
        return len(child_data["devices"])

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "devices" in child_data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "devices" not in child_data:
            return attributes

        devices = child_data["devices"]

        attributes["devices"] = devices

        return attributes


class FamilyLinkChildInfoSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for supervised child information."""

    _attr_icon = "mdi:account-child"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )
        self._attr_name = f"{child_name} Child Info"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_child_info"

    @property
    def native_value(self) -> str | None:
        """Return the child's display name."""
        child_data = self._get_child_data()
        if not child_data or "child" not in child_data:
            return None

        child = child_data["child"]
        if not child:
            return None

        return child.get("profile", {}).get("displayName", "Unknown")

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        return (
            self.coordinator.last_update_success
            and child_data is not None
            and "child" in child_data
            and child_data["child"] is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "child" not in child_data:
            return attributes

        child = child_data["child"]
        if not child:
            return attributes

        profile = child.get("profile", {})
        birthday = profile.get("birthday", {})

        attributes["user_id"] = child.get("userId")
        attributes["role"] = child.get("role")
        attributes["display_name"] = profile.get("displayName")
        attributes["given_name"] = profile.get("givenName")
        attributes["family_name"] = profile.get("familyName")
        attributes["email"] = profile.get("email")

        if birthday and all(
            birthday.get(k) is not None for k in ("year", "month", "day")
        ):
            attributes["birthday"] = (
                f"{birthday['year']}-{birthday['month']:02d}-{birthday['day']:02d}"
            )
        if "ageBandLabel" in child:
            attributes["age_band"] = child["ageBandLabel"]

        return attributes


class DailyLimitDeviceSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing daily limit quota for a specific device."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child_id, child_name)
        self._attr_name = f"{self._device_name} Daily Limit"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_{self._device_id}_daily_limit"
        self._attr_icon = "mdi:timer-outline"
        self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        self._attr_device_class = SensorDeviceClass.DURATION
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        """Return configured daily limit in minutes."""
        time_data = self._get_device_time_data()
        return time_data.get("daily_limit_minutes", 0) if time_data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})
        time_data = self._get_device_time_data() or {}
        attributes["enabled"] = time_data.get("daily_limit_enabled", False)
        return attributes


class ActiveBonusSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing active time bonus for a device."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child_id, child_name)

        self._attr_name = f"{self._device_name} Active Bonus"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_{self._device_id}_active_bonus"
        self._attr_icon = "mdi:clock-plus-outline"
        self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        self._attr_device_class = SensorDeviceClass.DURATION
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        """Return active bonus time in minutes."""
        time_data = self._get_device_time_data()
        return time_data.get("bonus_minutes", 0) if time_data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})
        time_data = self._get_device_time_data() or {}
        bonus_mins = time_data.get("bonus_minutes", 0)
        attributes["has_bonus"] = bonus_mins > 0
        return attributes


class FamilyLinkBatteryLevelSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for device battery level (from location data)."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:battery"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child_id, child_name=child_name
        )

        self._attr_name = f"{child_name} Battery Level"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_battery_level"

    @property
    def native_value(self) -> int | None:
        """Return the battery level percentage."""
        child_data = self._get_child_data()
        if not child_data or "location" not in child_data:
            return None

        location = child_data["location"]
        if not location:
            return None

        return location.get("battery_level")

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        child_data = self._get_child_data()
        if not (
            self.coordinator.last_update_success
            and child_data is not None
            and "location" in child_data
            and child_data["location"] is not None
        ):
            return False

        # Only available if we have battery data
        return child_data["location"].get("battery_level") is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        child_data = self._get_child_data()
        if not child_data or "location" not in child_data:
            return attributes

        location = child_data["location"]
        if not location:
            return attributes

        if location.get("source_device_name"):
            attributes["source_device"] = location["source_device_name"]

        if location.get("timestamp_iso"):
            attributes["last_update"] = location["timestamp_iso"]

        return attributes
