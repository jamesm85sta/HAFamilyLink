"""Base entity classes for Google Family Link integration."""

import logging
from datetime import time
from typing import Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .client.const import (
    DEFAULT_BEDTIME_END,
    DEFAULT_BEDTIME_START,
    DEFAULT_DAILY_LIMIT,
    DEFAULT_SCHOOL_END,
    DEFAULT_SCHOOL_START,
)
from .client.models import Device
from .const import (
    DOMAIN,
    LOGGER_NAME,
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
        try:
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
        finally:
            api_coroutine.close()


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
        parent_device = None

        if hasattr(device_registry, "async_get_device_by_identifier"):
            parent_device = device_registry.async_get_device_by_identifier(
                (DOMAIN, self._child_id), self.coordinator.config_entry
            )
        else:
            # Fallback manual iteration for Home Assistant versions prior to 2026.8
            for dev in device_registry.devices.values():
                if (DOMAIN, self._child_id) in dev.identifiers:
                    parent_device = dev
                    break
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
        try:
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
        finally:
            api_coroutine.close()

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
        """Convenience wrapper to get today's active bedtime schedule."""
        today_idx = dt_util.now().isoweekday()
        times = self.get_bedtime_for_day(today_idx)

        # If a valid schedule is returned for today, pass it through
        if times and len(times) == 2:
            return times

        # If no schedule exists for today, return the standard fallbacks
        return [DEFAULT_BEDTIME_START, DEFAULT_BEDTIME_END]

    def get_bedtime_for_day(self, target_day: int) -> list[time]:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not child.bedtime_enabled:
            return None
        if device and getattr(device, "bedtime", None):
            for entry in device.bedtime:
                if entry.day == target_day:
                    if entry.enabled:
                        return [
                            entry.start,
                            entry.end,
                        ]
                    return None
        if child.bedtime_schedule:
            for entry in child.bedtime_schedule:
                if entry.day == target_day:
                    if entry.enabled:
                        return [
                            entry.start,
                            entry.end,
                        ]
                    return None
            return None
        return [DEFAULT_BEDTIME_START, DEFAULT_BEDTIME_END]

    def get_today_schooltime(self) -> list[time]:
        today_idx = dt_util.now().isoweekday()
        times = self.get_schooltime_for_day(today_idx)
        if times and (len(times) == 2 or len(times) == 4):
            return times
        return [DEFAULT_SCHOOL_START, DEFAULT_SCHOOL_END]

    def get_schooltime_for_day(self, target_day) -> list[time]:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not child.school_time_enabled:
            return None
        times = []
        disabled_found = False

        if device and getattr(device, "schooltime", None):
            for entry in device.schooltime:
                if entry.day == target_day:
                    if entry.enabled:
                        times.append(entry.start)
                        times.append(entry.end)
                    else:
                        disabled_found = True
            if times:
                return sorted(times)
            if disabled_found:
                return None
        if child.school_time_schedule:
            for entry in child.school_time_schedule:
                if entry.day == target_day:
                    if entry.enabled:
                        times.append(entry.start)
                        times.append(entry.end)
                    else:
                        disabled_found = True
            if times:
                return sorted(times)
            return None
        return [DEFAULT_SCHOOL_START, DEFAULT_SCHOOL_END]
