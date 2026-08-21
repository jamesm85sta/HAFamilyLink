"""Button platform for Google Family Link integration."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from homeassistant.exceptions import HomeAssistantError
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util
from homeassistant.const import EntityCategory
from .client.models import Location
from .const import DOMAIN, LOGGER_NAME
from .coordinator import FamilyLinkDataUpdateCoordinator
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity
from .utils.tools import _verify_admin
from .client.models import FamilyLinkTarget

_LOGGER = logging.getLogger(LOGGER_NAME)
from custom_components.familylink.client.capabilities import (
    is_action_supported,
    CAPABILITY_RING,
    CAPABILITY_LOCATION_SHARING,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Family Link button entities from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    # Create button entities for each device of each child
    for child in coordinator.data.family.children.values():
        child_capabilities = set()
        # entities.append(FamilyLinkFocusButton(coordinator, child_id, child_name))

        for device in child.devices.values():
            capabilities = device.capabilities
            child_capabilities.update(capabilities)
            if CAPABILITY_RING in capabilities:
                entities.append(
                    RingDeviceButton(coordinator, device, child.id, child.name)
                )
        if CAPABILITY_LOCATION_SHARING in child_capabilities:
            entities.append(FamilyLinkRefreshLocationButton(coordinator, child))

            # # Create 4 time bonus buttons per device (15min, 30min, 60min, cancel)
            # entities.append(
            #     FamilyLinkTimeBonusButton(coordinator, device, child_id, child_name, 15)
            # )
            # entities.append(
            #     FamilyLinkTimeBonusButton(coordinator, device, child_id, child_name, 30)
            # )
            # entities.append(
            #     FamilyLinkTimeBonusButton(coordinator, device, child_id, child_name, 60)
            # )
            # entities.append(
            #     CancelTimeBonusButton(coordinator, device, child_id, child_name)
            # )

            # Ring button (make the device sound to help locate it)

    _LOGGER.debug("Created %d time bonus button entities", len(entities))
    async_add_entities(entities, update_before_add=True)


class FamilyLinkRefreshLocationButton(FamilyLinkAccountEntity, ButtonEntity):
    """Button to force a high-accuracy GPS location refresh for a child."""

    _attr_translation_key = "refresh_location_button"
    _attr_icon = "mdi:crosshairs-gps"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, child) -> None:
        """Initialize the button."""
        super().__init__(coordinator, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_refresh_location"

    async def async_press(self) -> None:
        """Handle the button press - force location refresh."""
        if not self.coordinator.data or not getattr(
            self.coordinator.data, "family", None
        ):
            raise HomeAssistantError("Family Link data is currently unavailable.")

        child = self.coordinator.data.family.children.get(self._child_id)
        if not child:
            raise HomeAssistantError(
                f"Child '{self._child_name}' ({self._child_id}) not found."
            )

        _LOGGER.info("Forcing location refresh for %s", self._child_name)
        location = await self.coordinator.client.devices.async_get_location(
            self._child_id, refresh=True
        )

        if not location:
            _LOGGER.warning(
                "Location refresh triggered for %s, but no data was returned.",
                self._child_name,
            )
            return

        child.location = Location(
            latitude=location.latitude,
            longitude=location.longitude,
            place_name=location.place_name,
            source_device_id=location.source_device_id,
            timestamp=location.timestamp_iso,
        )

        # Notify device_tracker immediately without refetching the full family payload
        self.coordinator.async_set_updated_data(self.coordinator.data)


class RingDeviceButton(FamilyLinkDeviceEntity, ButtonEntity):
    """Button to ring a Family Link device (make it sound to help locate it)."""

    _attr_translation_key = "ring_button"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: dict[str, Any],
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, device, child_id, child_name)
        self._attr_unique_id = f"{DOMAIN}_{child_id}_{device.id}_ring"
        self._attr_icon = "mdi:bell-ring"

    async def async_press(self) -> None:
        """Handle the button press - ring the device."""
        target = FamilyLinkTarget(self._child_id, self._device_id)
        _LOGGER.info(
            "Ringing device %s for %s",
            self._device_name,
            self._child_name,
        )

        success = await self.coordinator.client.devices.async_ring_device([target])

        if not success:
            _LOGGER.error("Failed to ring device %s", self._device_name)
        else:
            _LOGGER.info("Successfully rang device %s", self._device_name)


# class FamilyLinkTimeBonusButton(FamilyLinkDeviceEntity, ButtonEntity):
#     """Representation of a time bonus button for a Family Link device."""

#     def __init__(
#         self,
#         coordinator: FamilyLinkDataUpdateCoordinator,
#         device: dict[str, Any],
#         child_id: str,
#         child_name: str,
#         bonus_minutes: int,
#     ) -> None:
#         """Initialize the button."""
#         super().__init__(coordinator, device, child_id, child_name)

#         self._bonus_minutes = bonus_minutes
#         self._attr_name = f"{device['name']} +{bonus_minutes}min"
#         self._attr_unique_id = (
#             f"{DOMAIN}_{child_id}_{device['id']}_bonus_{bonus_minutes}min"
#         )
#         self._attr_icon = "mdi:clock-plus-outline"

#     async def async_press(self) -> None:
#         """Handle the button press."""

#         await _verify_admin(self)

#         if self.coordinator.client is None:
#             _LOGGER.error("Cannot add time bonus: client not connected")
#             return
#         _LOGGER.info(
#             "Adding %s minutes bonus to device %s for %s",
#             self._bonus_minutes,
#             self._device_name,
#             self._child_name,
#         )

#         success = await self.coordinator.client.async_add_time_bonus(
#             bonus_minutes=self._bonus_minutes,
#             device_id=self._device_id,
#             account_id=self._child_id,
#         )

#         if not success:
#             _LOGGER.error(
#                 "Failed to add %s minutes bonus to device %s",
#                 self._bonus_minutes,
#                 self._device_name,
#             )
#         else:
#             _LOGGER.info(
#                 "Successfully added %s minutes bonus to device %s",
#                 self._bonus_minutes,
#                 self._device_name,
#             )
#             # Refresh to update bonus sensor
#             await self.coordinator.async_request_refresh()


# class CancelTimeBonusButton(FamilyLinkDeviceEntity, ButtonEntity):
#     """Button to cancel/reset an active time bonus for a Family Link device."""

#     def __init__(
#         self,
#         coordinator: FamilyLinkDataUpdateCoordinator,
#         device: dict[str, Any],
#         child_id: str,
#         child_name: str,
#     ) -> None:
#         """Initialize the button."""
#         super().__init__(coordinator, device, child_id, child_name)
#         self._attr_name = f"{device['name']} Reset Bonus"
#         self._attr_unique_id = f"{DOMAIN}_{child_id}_{device['id']}_reset_bonus"
#         self._attr_icon = "mdi:clock-remove-outline"

#     @property
#     def available(self) -> bool:
#         """Return True if entity is available and bonus is active."""
#         if not super().available:
#             return False
#         time_data = self._get_device_time_data() or {}
#         return time_data.get("bonus_override_id") is not None

#     async def async_press(self) -> None:
#         """Handle the button press - cancel active bonus."""
#         # Get the override_id from coordinator data
#         await _verify_admin(self)

#         time_data = self._get_device_time_data() or {}
#         override_id = time_data.get("bonus_override_id")
#         if not override_id:
#             _LOGGER.warning(
#                 "Cannot cancel bonus for device %s: no active bonus found",
#                 self._device_name,
#             )
#             return

#         if self.coordinator.client is None:
#             _LOGGER.error("Cannot cancel time bonus: client not connected")
#             return

#         _LOGGER.info(
#             "Cancelling time bonus (override_id: %s) for device %s",
#             override_id,
#             self._device_name,
#         )

#         success = await self.coordinator.client.async_cancel_time_bonus(
#             override_id=override_id,
#             account_id=self._child_id,
#         )

#         if not success:
#             _LOGGER.error(
#                 "Failed to cancel time bonus for device %s", self._device_name
#             )
#         else:
#             _LOGGER.info(
#                 "Successfully cancelled time bonus for device %s",
#                 self._device_name,
#             )
#             # Refresh to update sensors
#             await self.coordinator.async_request_refresh()


# class FamilyLinkFocusButton(FamilyLinkAccountEntity, ButtonEntity):
#     """Button to start Focus Mode for a child based on selected target time."""

#     def __init__(self, coordinator, child_id: str, child_name: str) -> None:
#         super().__init__(coordinator, child_id, child_name)
#         self._attr_name = f"{self._child_name} Start Focus Mode"
#         self._attr_unique_id = f"familylink_focus_start_{self._child_id}"
#         self._attr_icon = "mdi:play-circle-outline"

#     async def async_press(self) -> None:
#         """Handle the button press."""
#         ent_reg = er.async_get(self.hass)

#         # Look up the child's time entity state
#         time_unique_id = f"familylink_focus_duration_{self._child_id}"
#         time_entity_id = ent_reg.async_get_entity_id("time", DOMAIN, time_unique_id)
#         if not time_entity_id:
#             _LOGGER.error(
#                 "Could not find the duration time entity for %s in the registry",
#                 self._child_name,
#             )
#             return
#         state = self.hass.states.get(time_entity_id)
#         _LOGGER.info(state)
#         duration_mins = 30  # Default fallback in minutes
#         target_dt = datetime.now()
#         focus_started = False
#         if state and state.state not in ("unknown", "unavailable"):
#             try:
#                 # State string comes back as "01:30:00"
#                 duration = datetime.strptime(state.state, "%H:%M:%S").time()
#                 duration_mins = max(duration.hour * 60 + duration.minute, 5)
#                 now_local = dt_util.now()
#                 target_time = now_local + timedelta(minutes=duration_mins)

#                 # Combine today's date with target time
#                 target_dt = now_local.replace(
#                     hour=target_time.hour,
#                     minute=target_time.minute,
#                     second=0,
#                     microsecond=0,
#                 )

#                 # If target time is earlier today than right now, assume it refers to tomorrow
#                 if target_dt <= now_local:
#                     target_dt += timedelta(days=1)

#                 focus_started = await self.coordinator.client.async_set_focus_mode(
#                     enable=True,
#                     account_id=self._child_id,
#                     whitelist=None,
#                     is_parent_request=False,
#                     end_time=target_dt,
#                 )

#             except ValueError:
#                 _LOGGER.info("Focus Mode for %s could not start", self._child_name)
#         if focus_started:
#             _LOGGER.info(
#                 "Starting Focus Mode for %s until %s (%d mins)",
#                 self._child_name,
#                 target_dt.strftime("%H:%M"),
#                 duration_mins,
#             )
