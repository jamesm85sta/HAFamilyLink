"""Device tracker platform for Google Family Link integration."""

import logging
from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client.capabilities import CAPABILITY_LOCATION_SHARING
from .const import CONF_ENABLE_LOCATION_TRACKING, DOMAIN
from .entity import FamilyLinkAccountEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Family Link device tracker entities from a config entry."""

    # Check if location tracking is enabled in integration options
    location_enabled = entry.options.get(
        CONF_ENABLE_LOCATION_TRACKING,
        entry.data.get(CONF_ENABLE_LOCATION_TRACKING, False),
    )
    if not location_enabled:
        return

    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []

    for child in coordinator.data.family.children.values():
        child_capabilities = set()
        for device in child.devices.values():
            capabilities = device.capabilities
            child_capabilities.update(capabilities)
        # Only create a tracker if the API returned location data for this child
        if CAPABILITY_LOCATION_SHARING in child_capabilities:
            entities.append(FamilyLinkDeviceTracker(coordinator, child))

    if entities:
        async_add_entities(entities, update_before_add=True)


class FamilyLinkDeviceTracker(FamilyLinkAccountEntity, TrackerEntity):
    """Representation of a Family Link device tracker for a child."""

    def __init__(self, coordinator, child) -> None:
        """Initialize the device tracker."""
        super().__init__(coordinator, child.id, child.first_name)

        self._attr_translation_key = "location"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_location"

    @property
    def source_type(self) -> SourceType:
        """Return the source type of the device tracker."""
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        """Return latitude value of the device."""
        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not getattr(child, "location", None):
            return None
        location = child.location
        return location.latitude

    @property
    def longitude(self) -> float | None:
        """Return longitude value of the device."""
        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not getattr(child, "location", None):
            return None
        location = child.location
        return location.longitude

    @property
    def location_accuracy(self) -> int:
        """Return the location accuracy of the device."""
        # Google Family Link doesn't consistently provide accuracy radius,
        # so returning a standard default (e.g., 10 meters) or 0 is safe.
        return 10

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attributes = dict(super().extra_state_attributes or {})
        child = self.coordinator.data.family.children.get(self._child_id)

        if not child or not getattr(child, "location", None):
            return attributes

        location = child.location

        if getattr(location, "place_name", None):
            attributes["place_name"] = location.place_name

        if getattr(location, "source_device_id", None):
            # Resolve the device ID to the friendly name if possible
            attributes["source_device_id"] = location.source_device_id

        if getattr(location, "source_device_name", None):
            # Resolve the device ID to the friendly name if possible
            attributes["source_device"] = location.source_device_name

        if getattr(location, "timestamp", None):
            attributes["location_timestamp"] = location.timestamp

        if getattr(location, "place_address", None):
            attributes["place_address"] = location.place_address

        return attributes
