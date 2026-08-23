"""The Google Family Link integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN, LOGGER_NAME
from .coordinator import FamilyLinkDataUpdateCoordinator
from .exceptions import FamilyLinkException
from .services import async_setup_services, async_unload_services

_LOGGER = logging.getLogger(LOGGER_NAME)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.DEVICE_TRACKER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
    Platform.NUMBER,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Google Family Link from a config entry."""
    _LOGGER.debug("Setting up Family Link integration")
    try:
        # Create coordinator for data updates
        coordinator = FamilyLinkDataUpdateCoordinator(hass, entry)

        # Perform initial data fetch
        await coordinator.async_config_entry_first_refresh()
        # Store coordinator in hass data
        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN][entry.entry_id] = coordinator

        if (
            coordinator.data
            and coordinator.data.family
            and coordinator.data.family.children
        ):
            device_registry = dr.async_get(hass)
            for child in coordinator.data.family.children.values():
                device_registry.async_get_or_create(
                    config_entry_id=entry.entry_id,
                    entry_type=dr.DeviceEntryType.SERVICE,
                    identifiers={(DOMAIN, child.id)},
                    name=f"{child.name} (Family Link)",
                    manufacturer="Google",
                    model="Family Link Account",
                )

        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        await async_setup_services(hass, coordinator)
        # await coordinator.client.focus_time_manager.async_restore_focus_timers()

        # Add options update listener
        entry.async_on_unload(entry.add_update_listener(async_options_updated))
        _LOGGER.info("Successfully set up Family Link integration")

        return True

    except FamilyLinkException as err:
        _LOGGER.debug("Failed to set up Family Link, will retry: %s", err)
        raise ConfigEntryNotReady(f"Failed to connect: {err}") from err
    except Exception as err:
        _LOGGER.debug("Unexpected error setting up Family Link, will retry: %s", err)
        raise ConfigEntryNotReady(f"Unexpected error: {err}") from err


async def async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update - reload the config entry."""
    _LOGGER.debug("Options updated, reloading integration")
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.debug("Unloading Family Link integration")

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        coordinator = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)

        if coordinator is not None:
            await coordinator.async_cleanup()

        # Unregister services if this was the last entry loaded
        if not hass.data.get(DOMAIN):
            await async_unload_services(hass)

    return unload_ok
