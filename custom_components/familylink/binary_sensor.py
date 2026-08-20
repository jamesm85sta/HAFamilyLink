"""Binary sensor platform for Google Family Link integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LOGGER_NAME
from .entity import FamilyLinkDeviceEntity

_LOGGER = logging.getLogger(LOGGER_NAME)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Family Link binary sensor entities from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []

    for child_id, child in (
        coordinator.data.family.children.items() if coordinator.data else []
    ):
        for device_id, device in child.devices.items():
            device_caps = device.capabilities or []

            # 1. Bedtime Active
            if "capabilityBedtime" in device_caps:
                entities.append(BedtimeActiveBinarySensor(coordinator, child, device))

            # 2. School Time Active
            if "capabilitySchoolTimeMode" in device_caps:
                entities.append(
                    SchoolTimeActiveBinarySensor(coordinator, child, device)
                )

            # 3. Daily Limit Reached
            if "capabilityAppUsageLimit" in device_caps:
                entities.append(
                    DailyLimitReachedBinarySensor(coordinator, child, device)
                )

    if entities:
        async_add_entities(entities, update_before_add=True)


class BedtimeActiveBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device is currently in bedtime window."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the bedtime active sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        self._attr_name = "bedtime_active"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{self._device_id}_bedtime_active"

    @property
    def available(self) -> bool:
        """Available if the parent has enabled Bedtime for this child/device."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return False

        # Check override first, then global
        device_bedtime = getattr(device, "bedtime", None)
        if device_bedtime:
            return device_bedtime.enabled
        return child.bedtime_enabled

    @property
    def is_on(self) -> bool:
        """Return True if current time is within the bedtime window."""
        if not self.available:
            return False

        times = self.get_today_bedtime()
        if not times or len(times) != 2:
            return False

        start_time, end_time = times
        now = dt_util.now().time()

        # Handle overnight wraparound (e.g., 21:00 to 07:00)
        if start_time > end_time:
            return now >= start_time or now <= end_time
        # Handle same-day window (e.g., 08:00 to 12:00)
        return start_time <= now <= end_time

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:sleep" if self.is_on else "mdi:sleep-off"


class SchoolTimeActiveBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device is currently in school time window."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the school time active sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        self._attr_name = "schooltime_active"
        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{self._device_id}_schooltime_active"
        )

    @property
    def available(self) -> bool:
        """Available if the parent has enabled School Time."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return False

        device_schooltime = getattr(device, "schooltime", None)
        if device_schooltime is not None:
            return any(slot.enabled for slot in device_schooltime)
        return child.school_time_enabled

    @property
    def is_on(self) -> bool:
        """Return True if current time is within ANY active school time slot."""
        if not self.available:
            return False

        # Assuming your helper returns a list of active slots for today
        # Or a flat list of start/end boundaries.
        # We will iterate through the raw schedule to be safe.
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id)

        now = dt_util.now()
        today_idx = now.isoweekday()
        now_time = now.time()

        # Get the active schedule (Device override takes precedence)
        schedule = getattr(device, "schooltime", None) or child.school_time_schedule
        if not schedule:
            return False

        for slot in schedule:
            # For child schedules, we check the day. Device overrides are inherently "today"
            if getattr(slot, "day", today_idx) == today_idx and slot.enabled:
                if slot.start <= now_time <= slot.end:
                    return True

        return False

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:school" if self.is_on else "mdi:school-outline"


class DailyLimitReachedBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device has reached its daily time limit."""

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the daily limit reached sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        self._attr_name = "daily_limit_reached"
        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{self._device_id}_daily_limit_reached"
        )

    @property
    def available(self) -> bool:
        """Available if limits are enabled today."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return False

        device_limit = getattr(device, "daily_limit_today", None)
        if device_limit:
            return device_limit.enabled

        if child.daily_limits_enabled and child.daily_limits_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.daily_limits_schedule:
                if entry.day == today_idx:
                    return entry.enabled
        return False

    @property
    def is_on(self) -> bool:
        """Return True if used minutes >= allowed minutes."""
        if not self.available:
            return False

        device = self.coordinator.data.family.children[self._child_id].devices[
            self._device_id
        ]

        allowed_minutes = self.get_today_daily_limit()
        used_minutes = getattr(device, "used_msec", 0) // 60000

        # If they hit or exceeded their limit, the sensor turns ON
        return used_minutes >= allowed_minutes

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:timer-alert" if self.is_on else "mdi:timer-check"
