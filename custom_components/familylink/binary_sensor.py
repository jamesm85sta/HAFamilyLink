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

    for child in coordinator.data.family.children.values() if coordinator.data else []:
        for device in child.devices.values():
            device_caps = device.capabilities or []
            entities.append(DailyLimitReachedBinarySensor(coordinator, child, device))
            if "capabilityBedtime" in device_caps:
                entities.append(BedtimeActiveBinarySensor(coordinator, child, device))
            if "capabilitySchoolTimeMode" in device_caps:
                entities.append(
                    SchoolTimeActiveBinarySensor(coordinator, child, device)
                )

    if entities:
        async_add_entities(entities, update_before_add=True)


class BedtimeActiveBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device is currently in bedtime window."""

    # _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "bedtime_active"

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the bedtime active sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)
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
            return any(entry.enabled for entry in device_bedtime)
        return child.bedtime_enabled

    @property
    def is_on(self) -> bool:
        """Return True if current time is within the bedtime window."""
        if not self.available:
            return False
        now = dt_util.now()
        now_time = now.time()
        today_idx = now.isoweekday()
        yesterday_idx = 7 if today_idx == 1 else today_idx - 1
        yesterday_bedtime = self.get_bedtime_for_day(yesterday_idx)
        if yesterday_bedtime and len(yesterday_bedtime) == 2:
            start_time, end_time = yesterday_bedtime
            if now_time <= end_time:
                return True

        today_bedtime = self.get_bedtime_for_day(today_idx)
        if today_bedtime and len(today_bedtime) == 2:
            start_time, end_time = today_bedtime
            if now_time >= start_time or now_time <= end_time:
                return True

        return False

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:sleep" if self.is_on else "mdi:sleep-off"


class SchoolTimeActiveBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device is currently in school time window."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "schooltime_active"

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the school time active sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)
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

    _attr_translation_key = "daily_limit_reached"

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the daily limit reached sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{self._device_id}_daily_limit_reached"
        )

    @property
    def available(self) -> bool:
        """Always available as long as we have data for the device."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        return bool(child and device)

    @property
    def is_on(self) -> bool:
        """Return True if used minutes >= allowed minutes."""
        if not self.available:
            return False

        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id)

        # 1. Check if a limit is even active today
        limit_active = False
        if getattr(device, "daily_limit_today", None):
            limit_active = device.daily_limit_today.enabled
        elif child.daily_limits_enabled and child.daily_limits_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.daily_limits_schedule:
                if entry.day == today_idx:
                    limit_active = entry.enabled
                    break

        # If there is no limit today, it's impossible to reach it!
        if not limit_active:
            return False

        # 2. Check if the active limit has been reached
        allowed_minutes = self.get_today_daily_limit()
        used_minutes = getattr(device, "used_msec", 0) // 60000

        return used_minutes >= allowed_minutes

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:timer-alert" if self.is_on else "mdi:timer-check"
