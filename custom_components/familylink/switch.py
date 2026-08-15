"""Switch platform for Google Family Link integration."""

from __future__ import annotations

import logging
from typing import Any
from familylink.client.models import Device

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ATTR_DEVICE_TYPE,
    ATTR_LAST_SEEN,
    ATTR_LOCKED,
    DEVICE_LOCK_ACTION,
    DEVICE_UNLOCK_ACTION,
    DOMAIN,
    LOGGER_NAME,
)
from .coordinator import FamilyLinkDataUpdateCoordinator
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity
from .utils.tools import _verify_admin
from .client.models import DeviceStatus, FamilyLinkTarget

_LOGGER = logging.getLogger(LOGGER_NAME)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Family Link switch entities from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    # Create switch entities for each child and their devices
    for child_data in (
        coordinator.data.family.children.values() if coordinator.data else []
    ):
        child_id = child_data.id
        child_name = child_data.first_name

        _LOGGER.debug("Creating switches for %s", child_name)

        # Create time limit control switches for this child
        # entities.append(FamilyLinkBedtimeSwitch(coordinator, child_id, child_name))
        # entities.append(FamilyLinkSchoolTimeSwitch(coordinator, child_id, child_name))
        # entities.append(FamilyLinkDailyLimitSwitch(coordinator, child_id, child_name))
        # entities.append(FamilyLinkFocusSwitch(coordinator, child_id, child_name))
        # Create device lock/unlock switches for each device
        for device in child_data.devices.values():
            entities.append(
                FamilyLinkDeviceLock(coordinator, device, child_id, child_name)
            )

    _LOGGER.debug("Created %d total switch entities", len(entities))
    async_add_entities(entities, update_before_add=True)


class FamilyLinkDeviceLock(FamilyLinkDeviceEntity, SwitchEntity):
    """Lock switch for the device."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: Device,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, device, child_id, child_name)
        self._attr_name = device.get(
            "name", f"{child_name} Device {self._device_id} Locked"
        )
        self._attr_unique_id = f"{DOMAIN}_{child_id}_{self._device_id}_lock"

    @property
    def is_on(self) -> bool:
        """Return True if device is locked."""
        device_id = self._device_id
        pending = self.coordinator.get_pending_device_state(
            device_id, DEVICE_LOCK_ACTION
        )
        if pending is not None:
            return pending

        if self.coordinator.data and hasattr(self.coordinator.data, "children"):
            child = self.coordinator.data.children.get(self._child_id)
            if child and hasattr(child, "devices"):
                device = child.devices.get(device_id)
                if device:
                    status = (
                        device.get("status")
                        if isinstance(device, dict)
                        else getattr(device, "status", None)
                    )
                    return status == DeviceStatus.LOCKED
        return False

    @property
    def icon(self) -> str:
        """Return dynamic icon based on device state."""
        if self.is_on:
            return "mdi:cellphone-lock"
        return "mdi:cellphone"  # Normal/usable

    async def toggle(self, state: bool) -> None:
        id = self._device_id
        self.coordinator.set_pending_device_state(id, DEVICE_LOCK_ACTION, state)
        self.async_write_ha_state()
        success = await self.coordinator.client.devices.async_toggle_device_lock(
            self._device_id, state
        )
        if not success:
            _LOGGER.error("Failed to unlock device %s", self._device_name)
            self.coordinator.set_pending_device_state(id, DEVICE_LOCK_ACTION, not state)
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self) -> None:
        await self.toggle(True)

    async def async_turn_off(self) -> None:
        await self.toggle(False)


class FamilyLinkBedtimeSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Representation of bedtime (downtime) control as a switch."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child_id, child_name)

        self._attr_name = f"{child_name} Bedtime"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_bedtime"
        self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if bedtime is enabled for today.

        Reads the effective state from appliedTimeLimits rather than the
        weekly revision, so that daily overrides (issue #114) are honored.
        Falls back to the weekly revision if the today-effective field is
        not populated (e.g. first refresh before appliedTimeLimits returns).
        """
        # Check for pending state first (takes precedence for 5 seconds after change)
        pending_state = self.coordinator.get_pending_time_limit_state(
            self._child_id, "bedtime"
        )
        if pending_state is not None:
            return pending_state
        child_data = self._get_child_data() or {}
        today = child_data.get("bedtime_enabled_today")
        if today is not None:
            return today
        weekly = child_data.get("bedtime_enabled")
        if weekly is not None:
            return weekly
        return False

    @property
    def icon(self) -> str:
        """Return the icon for the switch."""
        return "mdi:sleep" if self.is_on else "mdi:sleep-off"

    async def async_turn_on(self) -> None:
        """Enable bedtime."""
        await _verify_admin(self)
        if self.coordinator.client is None:
            _LOGGER.error("Cannot enable bedtime: client not connected")
            return
        _LOGGER.debug("Enabling bedtime for child %s", self._child_name)

        # Set pending state immediately for instant UI feedback
        self.coordinator.set_pending_time_limit_state(self._child_id, "bedtime", True)
        self.async_write_ha_state()

        success = await self.coordinator.client.async_enable_bedtime(
            account_id=self._child_id
        )

        if not success:
            _LOGGER.error("Failed to enable bedtime for %s", self._child_name)
            self.coordinator.set_pending_time_limit_state(
                self._child_id, "bedtime", None
            )
            self.async_write_ha_state()
        else:
            _LOGGER.info("Successfully enabled bedtime for %s", self._child_name)
            await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Disable bedtime."""
        await _verify_admin(self)
        if self.coordinator.client is None:
            _LOGGER.error("Cannot disable bedtime: client not connected")
            return
        _LOGGER.debug("Disabling bedtime for child %s", self._child_name)

        # Set pending state immediately for instant UI feedback
        self.coordinator.set_pending_time_limit_state(self._child_id, "bedtime", False)
        self.async_write_ha_state()

        success = await self.coordinator.client.async_disable_bedtime(
            account_id=self._child_id
        )

        if not success:
            _LOGGER.error("Failed to disable bedtime for %s", self._child_name)
            self.coordinator.set_pending_time_limit_state(
                self._child_id, "bedtime", None
            )
            self.async_write_ha_state()
        else:
            _LOGGER.info("Successfully disabled bedtime for %s", self._child_name)
            await self.coordinator.async_request_refresh()


class FamilyLinkSchoolTimeSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Representation of school time (evening limit) control as a switch."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child_id, child_name)
        self._attr_name = f"{child_name} School Time"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_school_time"
        self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if school time is enabled for today.

        Reads the effective state from appliedTimeLimits rather than the
        weekly revision, so that daily overrides (issue #114) are honored.
        Falls back to the weekly revision if the today-effective field is
        not populated.
        """
        # Check for pending state first (takes precedence for 5 seconds after change)
        pending_state = self.coordinator.get_pending_time_limit_state(
            self._child_id, "school_time"
        )
        if pending_state is not None:
            return pending_state
        child_data = self._get_child_data() or {}
        today = child_data.get("school_time_enabled_today")
        if today is not None:
            return today
        weekly = child_data.get("school_time_enabled")
        if weekly is not None:
            return weekly
        return False

    @property
    def icon(self) -> str:
        """Return the icon for the switch."""
        return "mdi:school" if self.is_on else "mdi:school-outline"

    async def async_turn_on(self) -> None:
        """Enable school time."""
        await _verify_admin(self)
        if self.coordinator.client is None:
            _LOGGER.error("Cannot enable school time: client not connected")
            return
        _LOGGER.debug("Enabling school time for child %s", self._child_name)

        self.coordinator.set_pending_time_limit_state(
            self._child_id, "school_time", True
        )
        self.async_write_ha_state()

        success = await self.coordinator.client.async_enable_school_time(
            account_id=self._child_id
        )

        if not success:
            _LOGGER.error("Failed to enable school time for %s", self._child_name)
            self.coordinator.set_pending_time_limit_state(
                self._child_id, "school_time", None
            )
            self.async_write_ha_state()
        else:
            _LOGGER.info("Successfully enabled school time for %s", self._child_name)
            await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Disable school time."""
        await _verify_admin(self)
        if self.coordinator.client is None:
            _LOGGER.error("Cannot disable school time: client not connected")
            return
        _LOGGER.debug("Disabling school time for child %s", self._child_name)

        self.coordinator.set_pending_time_limit_state(
            self._child_id, "school_time", False
        )
        self.async_write_ha_state()

        success = await self.coordinator.client.async_disable_school_time(
            account_id=self._child_id
        )

        if not success:
            _LOGGER.error("Failed to disable school time for %s", self._child_name)
            self.coordinator.set_pending_time_limit_state(
                self._child_id, "school_time", None
            )
            self.async_write_ha_state()
        else:
            _LOGGER.info("Successfully disabled school time for %s", self._child_name)
            await self.coordinator.async_request_refresh()


class FamilyLinkDailyLimitSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Representation of daily limit control as a switch."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child_id, child_name)

        self._attr_name = f"{child_name} Daily Limit"
        self._attr_unique_id = f"{DOMAIN}_{child_id}_daily_limit"
        self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if daily limit is enabled."""
        # Check for pending state first (takes precedence for 5 seconds after change)
        pending_state = self.coordinator.get_pending_time_limit_state(
            self._child_id, "daily_limit"
        )
        if pending_state is not None:
            return pending_state

        # Otherwise use actual state from API (read from time limit configuration)
        child_data = self._get_child_data() or {}
        daily_limit_enabled = child_data.get("daily_limit_enabled")
        if daily_limit_enabled is not None:
            return daily_limit_enabled
        # Default to False if unknown
        return False

    @property
    def icon(self) -> str:
        """Return the icon for the switch."""
        return "mdi:timer" if self.is_on else "mdi:timer-off"

    async def async_turn_on(self) -> None:
        """Enable daily limit."""
        await _verify_admin(self)
        if self.coordinator.client is None:
            _LOGGER.error("Cannot enable daily limit: client not connected")
            return
        _LOGGER.debug("Enabling daily limit for child %s", self._child_name)

        self.coordinator.set_pending_time_limit_state(
            self._child_id, "daily_limit", True
        )
        self.async_write_ha_state()

        success = await self.coordinator.client.async_enable_daily_limit(
            account_id=self._child_id
        )

        if not success:
            _LOGGER.error("Failed to enable daily limit for %s", self._child_name)
            self.coordinator.set_pending_time_limit_state(
                self._child_id, "daily_limit", None
            )
            self.async_write_ha_state()
        else:
            _LOGGER.info("Successfully enabled daily limit for %s", self._child_name)
            await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Disable daily limit."""
        await _verify_admin(self)
        if self.coordinator.client is None:
            _LOGGER.error("Cannot disable daily limit: client not connected")
            return
        _LOGGER.debug("Disabling daily limit for child %s", self._child_name)

        self.coordinator.set_pending_time_limit_state(
            self._child_id, "daily_limit", False
        )
        self.async_write_ha_state()

        success = await self.coordinator.client.async_disable_daily_limit(
            account_id=self._child_id
        )

        if not success:
            _LOGGER.error("Failed to disable daily limit for %s", self._child_name)
            self.coordinator.set_pending_time_limit_state(
                self._child_id, "daily_limit", None
            )
            self.async_write_ha_state()
        else:
            _LOGGER.info("Successfully disabled daily limit for %s", self._child_name)
            await self.coordinator.async_request_refresh()


class FamilyLinkFocusSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Master Switch for controlling and enforcing Focus Mode."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the switch entity."""
        super().__init__(coordinator, child_id, child_name)

        self._attr_name = f"{self._child_name} Focus Mode Master"
        self._attr_unique_id = f"familylink_focus_mode_master_{self._child_id}"
        self._attr_icon = "mdi:center-focus-strong"
        self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if Focus mode is currently active."""
        focus_data = self.coordinator.data.get("focus_mode", {}).get(self._child_id, {})
        return focus_data.get("is_active", False)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await _verify_admin(self)
        """Turn on focus mode indefinitely (Parent Lock)."""
        if self.coordinator.client is None:
            _LOGGER.error("Cannot enable focus mode: client not connected")
            return
        _LOGGER.info("Enabling Focus Mode (Master Switch) for %s", self._child_name)

        await self.coordinator.client.async_set_focus_mode(
            enable=True,
            account_id=self._child_id,
            whitelist=None,
            is_parent_request=True,
            end_time=None,
        )
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await _verify_admin(self)
        """Turn off focus mode."""
        _LOGGER.info("Disabling Focus Mode for %s", self._child_name)
        await self.coordinator.client.async_set_focus_mode(
            enable=False,
            account_id=self._child_id,
            whitelist=None,
            is_parent_request=True,
            end_time=None,
        )
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose hidden details to the Home Assistant UI."""
        attributes = dict(super().extra_state_attributes or {})
        focus_data = self.coordinator.data.get("focus_mode", {}).get(self._child_id, {})
        additional_attributes = {
            "parental_lock": focus_data.get("parental_lock", False),
            "locked_by": "Parent" if focus_data.get("parental_lock") else "Child",
            "end_time": focus_data.get("end_time"),
        }
        attributes.update(additional_attributes)
        return attributes
