"""Binary sensor platform for Google Family Link integration."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    LOGGER_NAME,
)
from .coordinator import FamilyLinkDataUpdateCoordinator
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

    # Check if data is available (should be after async_config_entry_first_refresh)
    if not coordinator.data or "children_data" not in coordinator.data:
        _LOGGER.error(
            "No children data in coordinator after first refresh — "
            "binary sensors will NOT be created. "
            "coordinator.data keys: %s",
            list(coordinator.data.keys()) if coordinator.data else None,
        )
        return

    # Get device registry
    device_registry = dr.async_get(hass)

    # Create binary sensors for each child's devices
    for child_data in coordinator.data.get("children_data", []):
        child_id = child_data["child_id"]
        child_name = child_data["child_name"]

        _LOGGER.debug(f"Creating binary sensors for child: {child_name}")

        # Ensure parent device (child account) exists in device registry
        device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, child_id)},
            name=f"{child_name} (Family Link)",
            manufacturer="Google",
            model="Family Link Account",
        )

        # Create binary sensors for each device
        for device in child_data.get("devices", []):
            # Bedtime active sensor
            entities.append(
                BedtimeActiveBinarySensor(
                    coordinator,
                    device,
                    child_id,
                    child_name,
                )
            )

            # School time active sensor
            entities.append(
                SchoolTimeActiveBinarySensor(
                    coordinator,
                    device,
                    child_id,
                    child_name,
                )
            )

            # Daily limit reached sensor
            entities.append(
                DailyLimitReachedBinarySensor(
                    coordinator,
                    device,
                    child_id,
                    child_name,
                )
            )

    _LOGGER.debug(f"Created {len(entities)} binary sensor entities")
    async_add_entities(entities, update_before_add=True)


class BedtimeActiveBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device is currently in bedtime window."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: dict[str, Any],
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the bedtime active sensor."""
        super().__init__(coordinator, device, child_id, child_name)

        self._attr_name = f"{self._device_name} Bedtime Active"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_{self._device_id}_bedtime_active"

    @property
    def is_on(self) -> bool:
        """Return True if device is currently in bedtime window."""
        time_data = self._get_device_time_data()
        if not time_data:
            return False
        return time_data.get("bedtime_active", False)

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:sleep" if self.is_on else "mdi:sleep-off"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        time_data = self._get_device_time_data()
        if not time_data:
            return attributes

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

        return attributes


class SchoolTimeActiveBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device is currently in school time window."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: dict[str, Any],
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the school time active sensor."""
        super().__init__(coordinator, device, child_id, child_name)

        self._attr_name = f"{self._device_name} School Time Active"
        self._attr_unique_id = (
            f"{DOMAIN}_{child_id}_{self._device_id}_schooltime_active"
        )

    @property
    def is_on(self) -> bool:
        """Return True if device is currently in school time window."""
        time_data = self._get_device_time_data()
        if not time_data:
            return False

        return time_data.get("schooltime_active", False)

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:school" if self.is_on else "mdi:school-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})

        time_data = self._get_device_time_data()
        if not time_data:
            return attributes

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


class DailyLimitReachedBinarySensor(FamilyLinkDeviceEntity, BinarySensorEntity):
    """Binary sensor indicating if device has reached its daily time limit."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: dict[str, Any],
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the daily limit reached sensor."""
        super().__init__(coordinator, device, child_id, child_name)

        self._attr_name = f"{self._device_name} Daily Limit Reached"
        self._attr_unique_id = (
            f"{DOMAIN}_{child_id}_{self._device_id}_daily_limit_reached"
        )

    @property
    def is_on(self) -> bool:
        """Return True if device has reached or exceeded its daily limit (ignoring bonus)."""
        time_data = self._get_device_time_data()
        if not time_data:
            return False

        # Use daily_limit_remaining which ignores bonus time
        daily_limit_remaining = time_data.get("daily_limit_remaining")
        if daily_limit_remaining is None:
            return False

        return daily_limit_remaining <= 0

    @property
    def icon(self) -> str:
        """Return the icon for the sensor."""
        return "mdi:timer-alert" if self.is_on else "mdi:timer-check"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""

        attributes = dict(super().extra_state_attributes or {})

        time_data = self._get_device_time_data()
        if not time_data:
            return attributes

        remaining_minutes = time_data.get("remaining_minutes")
        if remaining_minutes is not None:
            attributes["remaining_minutes"] = remaining_minutes

        return attributes
