"""Base entity classes for Google Family Link integration."""

from typing import Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FamilyLinkDataUpdateCoordinator


class FamilyLinkBaseEntity(CoordinatorEntity):
    """Grandparent class handling shared child data lookup."""

    def __init__(self, coordinator, child_id: str, child_name: str) -> None:
        super().__init__(coordinator)
        self._child_id = child_id
        self._child_name = child_name

    def _get_child_data(self) -> dict[str, Any] | None:
        """Get coordinator data for this specific child."""
        if not getattr(self, "coordinator", None) or not self.coordinator.data:
            return None

        for child_data in self.coordinator.data.get("children_data", []):
            if child_data.get("child_id") == self._child_id:
                return child_data
        return None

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


class FamilyLinkDeviceEntity(FamilyLinkBaseEntity):
    """Base class for entities attached to a physical device (phone/tablet)."""

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: dict,
        child_id: str,
        child_name: str,
    ) -> None:
        """Initialize the base device entity."""
        super().__init__(coordinator, child_id, child_name)
        self._device = device
        self._device_id = device["id"]
        self._device_name = device.get("name", f"{child_name} Device {self._device_id}")

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information linking to the physical phone."""
        device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{self._child_id}_{self._device_id}")},
            name=self._device_name,
            manufacturer="Google",
            model=self._device.get("model", "Family Link Device"),
            sw_version=self._device.get("version"),
        )

        # Safely look up the parent device's internal HA registry ID
        device_registry = dr.async_get(self.coordinator.hass)
        parent_device = device_registry.async_get_device(
            identifiers={(DOMAIN, self._child_id)}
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

    def _get_device_time_data(self) -> dict[str, Any] | None:
        """Get time data for this device."""
        child_data = self._get_child_data() or {}
        devices_time_data = child_data.get("devices_time_data", {})
        return devices_time_data.get(self._device_id, None)
