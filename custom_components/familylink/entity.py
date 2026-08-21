"""Base entity classes for Google Family Link integration."""

import logging
from datetime import time
from typing import Any

from homeassistant.util import dt as dt_util

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client.models import Device
from .const import (
    DOMAIN,
    LOGGER_NAME,
)
from .client.const import (
    DEFAULT_BEDTIME_END,
    DEFAULT_BEDTIME_START,
    DEFAULT_SCHOOL_START,
    DEFAULT_SCHOOL_END,
    DEFAULT_DAILY_LIMIT,
)

from .coordinator import FamilyLinkDataUpdateCoordinator
from .utils.tools import _verify_admin

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyLinkBaseEntity(CoordinatorEntity):
    """Grandparent class handling shared child data lookup."""

    def __init__(self, coordinator, child_id: str, child_name: str) -> None:
        super().__init__(coordinator)
        self._child_id = child_id
        self._child_name = child_name
        self._attr_has_entity_name = True

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return self.coordinator.last_update_success


class FamilyLinkAccountEntity(FamilyLinkBaseEntity):
    """Base class for entities attached to the Child Account directly."""

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information linking to the Child Account."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._child_id)},
            name=f"{self._child_name} (Family Link)",
            manufacturer="Google",
            model="Family Link Account",
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return base entity state attributes."""
        return {
            "child_id": self._child_id,
            "child_name": self._child_name,
        }

    async def async_execute_child_action(
        self,
        is_admin_func: bool,
        pending_key: str,
        optimistic_state: Any,
        revert_state: Any,
        api_coroutine,
        error_message: str,
    ) -> None:
        if is_admin_func:
            await _verify_admin(self)

        # 1. Apply Optimism
        self.coordinator.set_pending_child_state(
            self._child_id, pending_key, optimistic_state
        )
        self.coordinator.async_set_updated_data(self.coordinator.data)

        # 2. Execute the API Call
        success = await api_coroutine

        # 3. Handle Failure (Revert)
        if not success:
            _LOGGER.error("%s: %s", error_message, self._child_name)
            self.coordinator.set_pending_child_state(
                self._child_id, pending_key, revert_state
            )
            self.coordinator.async_set_updated_data(self.coordinator.data)

        # 4. Sync Everything
        await self.coordinator.async_request_refresh()


class FamilyLinkDeviceEntity(FamilyLinkBaseEntity):
    """Base class for entities attached to a physical device (phone/tablet)."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: Device,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the base device entity."""
        super().__init__(coordinator, child_id, child_name)
        self.model = "Google v1"
        self._device_id = device.id
        self._device_name = device.name
        self._attr_has_entity_name = True

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information linking to the physical phone."""
        device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{self._child_id}_{self._device_id}")},
            name=self._device_name,
            manufacturer="Google",
            model=self.model or "Family Link Device",
            sw_version="1.0",
        )

        # Safely look up the parent device's internal HA registry ID
        device_registry = dr.async_get(self.coordinator.hass)
        parent_device = device_registry.async_get_device_by_identifier(
            (DOMAIN, self._child_id), self.coordinator.config_entry
        )
        if parent_device:
            device_info["via_device_id"] = parent_device.id
        return device_info

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return base entity state attributes."""
        return {
            "device_id": self._device_id,
            "device_name": self._device_name,
            "child_id": self._child_id,
            "child_name": self._child_name,
        }

    async def async_execute_device_action(
        self,
        is_admin_func: bool,
        pending_key: str,
        optimistic_state: Any,
        revert_state: Any,
        api_coroutine,  # The actual API call
        error_message: str,
    ) -> None:
        if is_admin_func:
            await _verify_admin(self)

        # 1. Apply Optimism
        self.coordinator.set_pending_device_state(
            self._device_id, pending_key, optimistic_state
        )
        self.coordinator.async_set_updated_data(self.coordinator.data)

        # 2. Execute the API Call
        success = await api_coroutine

        # 3. Handle Failure (Revert)
        if not success:
            _LOGGER.error("%s: %s", error_message, self._device_name)
            self.coordinator.set_pending_device_state(
                self._device_id, pending_key, revert_state
            )
            self.coordinator.async_set_updated_data(self.coordinator.data)

        # 4. Sync Everything
        await self.coordinator.async_request_refresh()

    def get_today_daily_limit(self) -> int:
        """Shared logic to determine today's target limit."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child:
            return DEFAULT_DAILY_LIMIT

        # 1. The Explicit Override Value
        if getattr(device, "daily_limit_today", None):
            return device.daily_limit_today.minutes

        # 2. The Normal Schedule Value
        if child.daily_limits_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.daily_limits_schedule:
                if entry.day == today_idx:
                    return entry.minutes

        # 3. Generic Fallback
        return DEFAULT_DAILY_LIMIT

    def get_today_bedtime(self) -> list[time]:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child:
            return [DEFAULT_BEDTIME_START, DEFAULT_BEDTIME_END]
        if getattr(device, "bedtime", None):
            if device.bedtime.enabled == True:
                return [
                    device.bedtime.start,
                    device.bedtime.end,
                ]
        if child.bedtime_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.bedtime_schedule:
                if entry.day == today_idx:
                    return [
                        entry.start,
                        entry.end,
                    ]
        return [DEFAULT_BEDTIME_START, DEFAULT_BEDTIME_END]

    def get_today_schooltime(self) -> list[time]:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        times = []
        if not child:
            return [DEFAULT_SCHOOL_START, DEFAULT_SCHOOL_END]
        if getattr(device, "schooltime", None):
            for item in device.schooltime:
                if item.enabled == True:
                    times.append(item.start)
                    times.append(item.end)
        if times:
            return sorted(times)
        if child.school_time_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.school_time_schedule:
                if entry.day == today_idx:
                    times.append(entry.start)
                    times.append(entry.end)
        if times:
            return sorted(times)
        return [DEFAULT_SCHOOL_START, DEFAULT_SCHOOL_END]
