from homeassistant.components.select import SelectEntity
from .entity import FamilyLinkAccountEntity
from .const import (
    DOMAIN,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from typing import Any


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Family Link switch entities from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    # Create switch entities for each child and their devices
    for child_id, child in (
        coordinator.data.family.children.items() if coordinator.data else []
    ):
        entities.append(FamilyLinkAppSelector(coordinator, child))
    async_add_entities(entities, update_before_add=True)


class FamilyLinkAppSelector(FamilyLinkAccountEntity, SelectEntity):
    """A selector to choose which app to target for management."""

    def __init__(self, coordinator, child) -> None:
        super().__init__(coordinator, child.id, child.first_name)
        self._attr_name = "Target App"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_target_app"
        self._attr_icon = "mdi:application-cog"
        self._attr_current_option = None

    @property
    def options(self) -> list[str]:
        """Dynamically generate the dropdown list from installed apps."""
        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not child.apps:
            return ["No apps found"]

        # Pull friendly titles, filter out None, and sort alphabetically
        app_titles = [app.title for app in child.apps if app.title]
        return sorted(app_titles)

    async def async_select_option(self, option: str) -> None:
        """Update the selected app in Home Assistant's state."""
        self._attr_current_option = option
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the supervision data for the currently selected app."""
        attributes = dict(super().extra_state_attributes or {})

        # If nothing is selected yet, return empty
        if not self._attr_current_option:
            return attributes

        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not child.apps:
            return attributes

        # Find the specific App object matching the selected dropdown title
        selected_app = next(
            (app for app in child.apps if app.title == self._attr_current_option), None
        )

        if selected_app:
            attributes.update(
                {
                    "package_name": selected_app.package_name,
                    "icon_url": selected_app.icon_url,
                    "is_blocked": selected_app.is_blocked,
                    "is_always_allowed": selected_app.is_always_allowed,
                    "has_daily_limit": selected_app.has_daily_limit,
                    "daily_limit": selected_app.daily_limit,
                }
            )

        return attributes
