"""Support for Google Family Link time entities."""

from datetime import time
import logging

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Family Link time platform."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []

    # Loop over children so one entity is created per child
    for child_data in coordinator.data.get("children_data", []):
        child_id = child_data["child_id"]
        child_name = child_data["child_name"]
        entities.append(FocusModsDurationEntity(coordinator, child_id, child_name))

    async_add_entities(entities)


class FocusModsDurationEntity(CoordinatorEntity, TimeEntity):
    """Time entity to select the target clock time when Focus Mode ends."""

    def __init__(self, coordinator, child_id: str, child_name: str) -> None:
        """Initialize the time entity."""
        super().__init__(coordinator)
        self._child_id = child_id
        self._child_name = child_name

        self._attr_name = f"{self._child_name} Focus Mode Duration"
        self._attr_unique_id = f"familylink_focus_duration_{self._child_id}"
        self._attr_icon = "mdi:clock-end"

        # Default end time to 45 mins
        self._attr_native_value = time(0, 45)

    @property
    def device_info(self) -> dict:
        """Attach this entity specifically to the Child Account Device (not the phone)."""
        return {
            "identifiers": {(DOMAIN, self._child_id)},
            "name": self._child_name,
        }

    async def async_set_value(self, value: time) -> None:
        """Save the selected clock time when changed in the UI."""
        self._attr_native_value = value
        self.async_write_ha_state()
