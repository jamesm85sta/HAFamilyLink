"""Sensor platform for Google Family Link integration."""

from __future__ import annotations

from datetime import timedelta
import json
import logging
from homeassistant.util import dt as dt_util
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ENABLE_LOCATION_TRACKING, DOMAIN, LOGGER_NAME
from .coordinator import FamilyLinkDataUpdateCoordinator
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity

_LOGGER = logging.getLogger(LOGGER_NAME)


from .client.capabilities import (
    CAPABILITY_TODAY_ONLY_OVERRIDES,
    CAPABILITY_ON_DEMAND_LOCK_DEVICE,
    CAPABILITY_RING,
    CAPABILITY_BATTERY_REPORTING,
)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []

    for child_id, child in coordinator.data.family.children.items():
        # ... (Child-level entities here) ...

        for device_id, device in child.devices.items():
            device_caps = device.capabilities or []

            # 1. Base Entities (Always spawned)
            entities.extend(
                [
                    FamilyLinkScreenTimeSensor(coordinator, child, device=device),
                    ScreenTimeRemainingSensor(coordinator, child, device),
                    DailyLimitDeviceSensor(
                        coordinator, child, device
                    ),  # The read-only state
                ]
            )

            # 2. Capability-Gated Entities!

            # Only spawn override controls if the device supports today-only overrides
            if CAPABILITY_TODAY_ONLY_OVERRIDES in device_caps:  #
                entities.extend(
                    [
                        DailyLimitDeviceNumber(coordinator, child, device),
                        ClearOverrideButton(coordinator, child, device),
                    ]
                )

            # Only spawn the lock switch if the device supports on-demand locking
            if CAPABILITY_ON_DEMAND_LOCK_DEVICE in device_caps:  #
                entities.append(DeviceLockSwitch(coordinator, child, device))

            # Only spawn the ring button if the device supports it
            if CAPABILITY_RING in device_caps:  # [cite: 9]
                entities.append(RingDeviceButton(coordinator, child, device))

            # Only spawn the battery sensor if the device reports it
            if CAPABILITY_BATTERY_REPORTING in device_caps:  # [cite: 9]
                entities.append(
                    FamilyLinkBatteryLevelSensor(coordinator, child, device)
                )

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
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None
        if not child.daily_limits_enabled:
            return None
        if getattr(device, "daily_limit_today", None):
            return device.daily_limit_today.minutes
        if getattr(child, "daily_limit_today", None):
            return child.daily_limit_today.minutes

        if device.is_bonus_active:
            pass  # TODO: add stuff here

        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device:
            return {}

        attributes = dict(super().extra_state_attributes or {})

        attributes["total_allowed_minutes"] = (
            self.coordinator.data.children[self._child_id]
            .devices[self._device_id]
            .daily_limit_today.minutes
        )
        attributes["used_minutes"] = (
            self.coordinator.data.family.children[self._child_id]
            .devices[self._device_id]
            .used_msec
        ) // 60000
        attributes["daily_limit_enabled"] = self.coordinator.data.children[
            self._child_id
        ].daily_limits_enabled

        # Calculate percentage used
        used = (
            self.coordinator.data.family.children[self._child_id]
            .devices[self._device_id]
            .used_msec
        ) // 60000
        limit = 0
        limit_list = (
            self.coordinator.data.family.children[self._child_id]
            .devices[self._device_id]
            .daily_limits
        )
        if len(limit_list) > 0:
            limit = limit_list.minutes
            used = (
                self.coordinator.data.family.children[self._child_id]
                .devices[self._device_id]
                .used_msec
            ) // 60000

        attributes["percentage_used"] = (
            round((used / limit) * 100, 1) if limit and limit > 0 else 0
        )
        return attributes


class NextRestrictionSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing the next upcoming time restriction."""

    # TODO:Instead of doing math, just return the absolute UTC datetime object of the next restriction (e.g., 2026-08-17T20:00:00Z).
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
        self._attr_device_calss = SensorDeviceClass.TIMESTAMP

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
    """Unified screen time sensor providing Today's state and historical attributes."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:timer-outline"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child,
        device=None,
    ) -> None:
        """Initialize the unified sensor."""
        # If device is passed, we act as a Device Entity, otherwise an Account Entity
        if device:
            super().__init__(coordinator, device, child.id, child.first_name)
            self._is_device = True
            self._attr_name = f"{device.name} Screen Time"
            self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_screen_time"
        else:
            super().__init__(coordinator, child.id, child.first_name)
            self._is_device = False
            self._attr_name = f"{child.first_name} Total Screen Time"
            self._attr_unique_id = f"{DOMAIN}_{child.id}_total_screen_time"

    def _get_target(self):
        """Get the specific child or device object from coordinator."""
        if not self.coordinator.data:
            return None
        child = self.coordinator.data.family.children.get(self._child_id)
        if not child:
            return None
        return child.devices.get(self._device_id) if self._is_device else child

    def _format_top_apps(self, report) -> list:
        """Helper to safely slice and format the top 10 apps."""
        if not report or not report.app_breakdown:
            return []

        sorted_apps = sorted(
            report.app_breakdown.items(), key=lambda x: x[1], reverse=True
        )
        return [
            {
                "name": name,
                "minutes": round(seconds / 60),
                "formatted": f"{int(seconds // 3600)}h {int((seconds % 3600) // 60)}m",
            }
            for name, seconds in sorted_apps[:10]
        ]

    @property
    def native_value(self) -> int | None:
        """The main dashboard state is ALWAYS 'Today'."""
        target = self._get_target()
        if not target or not target.screen_time_reports:
            return None

        today = target.screen_time_reports.get("today")
        return round(today.total_seconds / 60) if today else 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose all periods and top apps as structured attributes."""
        attributes = dict(super().extra_state_attributes or {})
        target = self._get_target()

        if not target or not target.screen_time_reports:
            return attributes

        reports = target.screen_time_reports
        today = reports.get("today")
        seven_day = reports.get("7_day")
        thirty_day = reports.get("30_day")

        attributes.update(
            {
                "today_top_apps": self._format_top_apps(today),
                "7_day_total_minutes": round(seven_day.total_seconds / 60)
                if seven_day
                else 0,
                "7_day_top_apps": self._format_top_apps(seven_day),
                "30_day_total_minutes": round(thirty_day.total_seconds / 60)
                if thirty_day
                else 0,
                "30_day_top_apps": self._format_top_apps(thirty_day),
            }
        )

        return attributes


class FamilyLinkAppSupervisionSensor:
    pass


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
