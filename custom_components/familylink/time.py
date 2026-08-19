"""Support for Google Family Link time entities."""

import logging
from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .client.capabilities import CAPABILITY_TODAY_ONLY_OVERRIDES
from .client.models import FamilyLinkTarget
from .const import (
    CHILD_BEDTIME_SCHEDULE,
    DEVICE_TODAY_BT_END_VAL_OVERRIDE,
    DEVICE_TODAY_BT_OVERRIDE,
    DEVICE_TODAY_BT_ST_VAL_OVERRIDE,
    DEVICE_TODAY_ST_OVERRIDE,
    DOMAIN,
    CHILD_SCHOOLTIME_SCHEDULE,
    DEVICE_TODAY_ST_ST_VAL_OVERRIDE,
    DEVICE_TODAY_ST_END_VAL_OVERRIDE,
)
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    for child in coordinator.data.family.children.values() if coordinator.data else []:
        child_capabilities = set()

        for device in child.devices.values():
            capabilities = device.capabilities
            child_capabilities.update(capabilities)
            if CAPABILITY_TODAY_ONLY_OVERRIDES in capabilities:
                entities.append(BedtimeTodayEndEntity(coordinator, child, device))
                entities.append(BedtimeTodayStartEntity(coordinator, child, device))
                entities.append(SchooltimeTodayEndEntity(coordinator, child, device))
                entities.append(SchooltimeTodayStartEntity(coordinator, child, device))
        async_add_entities(entities, update_before_add=True)


class BedtimeTodayStartEntity(FamilyLinkDeviceEntity, TimeEntity):
    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_name = f"{device.name} Bedtime Today Start"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_bedtime_today_start"
        self._attr_icon = "mdi:clock-end"

    @property
    def available(self) -> bool:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        pending_sc = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_BEDTIME_SCHEDULE
        )
        if pending_sc is not None:
            return pending_sc
        pending_or = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_BT_OVERRIDE
        )
        if pending_or is not None:
            return pending_or
        if not child:
            return False
        if not child.bedtime_enabled:
            return False
        if getattr(device, "bedtime", None):
            return device.bedtime.enabled
        if child.bedtime_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.bedtime_schedule:
                if entry.day == today_idx:
                    return entry.enabled
        return False

    @property
    def native_value(self) -> time | None:
        pending = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_BT_ST_VAL_OVERRIDE
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None
        return (self.get_today_bedtime())[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Let the UI know if this is an override or the standard schedule."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        return {
            "is_override_active": device.bedtime.enabled
            if getattr(device, "bedtime", None)
            else False
        }

    async def async_set_value(self, value: time) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        end = (self.get_today_bedtime())[1]
        api_call = self.coordinator.client.bedtime.async_update_bedtime_override(
            [target],
            enable=True,
            start=value,
            end=end,
        )
        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_BT_ST_VAL_OVERRIDE,
            optimistic_state=value,
            revert_state=self.native_value,
            api_coroutine=api_call,
            error_message="Failed to set bedtime override",
        )


class BedtimeTodayEndEntity(FamilyLinkDeviceEntity, TimeEntity):
    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_name = f"{device.name} Bedtime Today Stop"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_bedtime_today_end"
        self._attr_icon = "mdi:clock-end"

    @property
    def available(self) -> bool:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        pending_sc = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_BEDTIME_SCHEDULE
        )
        if pending_sc is not None:
            return pending_sc
        pending_or = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_BT_OVERRIDE
        )
        if pending_or is not None:
            return pending_or
        if not child:
            return False
        if not child.bedtime_enabled:
            return False
        if getattr(device, "bedtime", None):
            return device.bedtime.enabled
        if child.bedtime_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.bedtime_schedule:
                if entry.day == today_idx:
                    return entry.enabled
        return False

    @property
    def native_value(self) -> time | None:
        pending = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_BT_END_VAL_OVERRIDE
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None
        return (self.get_today_bedtime())[1]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Let the UI know if this is an override or the standard schedule."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        return {
            "is_override_active": device.bedtime.enabled
            if getattr(device, "bedtime", None)
            else False
        }

    async def async_set_value(self, value: time) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        start = (self.get_today_bedtime())[0]
        api_call = self.coordinator.client.bedtime.async_update_bedtime_override(
            [target],
            enable=True,
            start=start,
            end=value,
        )
        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_BT_END_VAL_OVERRIDE,
            optimistic_state=value,
            revert_state=self.native_value,
            api_coroutine=api_call,
            error_message="Failed to set bedtime override",
        )


class SchooltimeTodayStartEntity(FamilyLinkDeviceEntity, TimeEntity):
    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_name = f"{device.name} School Time Today Start"
        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{device.id}_school_time_today_start"
        )
        self._attr_icon = "mdi:clock-end"

    @property
    def available(self) -> bool:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        pending_sc = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_SCHOOLTIME_SCHEDULE
        )
        if pending_sc is not None:
            return pending_sc
        pending_or = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_ST_OVERRIDE
        )
        if pending_or is not None:
            return pending_or
        if not child:
            return False
        if not child.school_time_enabled:
            return False
        if getattr(device, "schooltime", None):
            return any(item.enabled for item in device.schooltime)
        if child.school_time_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.school_time_schedule:
                if entry.day == today_idx:
                    return entry.enabled
        return False

    @property
    def native_value(self) -> time | None:
        pending = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_ST_ST_VAL_OVERRIDE
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None
        return (self.get_today_schooltime())[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Let the UI know if this is an override or the standard schedule."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        return {
            "is_override_active": any(item.enabled for item in device.schooltime)
            if getattr(device, "schooltime", None)
            else False
        }

    async def async_set_value(self, value: time) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        end = (self.get_today_schooltime())[-1]
        api_call = (
            self.coordinator.client.school_time.async_update_school_time_override(
                [target],
                enable=True,
                start=value,
                end=end,
            )
        )
        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_ST_ST_VAL_OVERRIDE,
            optimistic_state=value,
            revert_state=self.native_value,
            api_coroutine=api_call,
            error_message="Failed to set school time override",
        )


class SchooltimeTodayEndEntity(FamilyLinkDeviceEntity, TimeEntity):
    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_name = f"{device.name} School Time Today Stop"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_school_time_today_end"
        self._attr_icon = "mdi:clock-end"

    @property
    def available(self) -> bool:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        pending_sc = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_SCHOOLTIME_SCHEDULE
        )
        if pending_sc is not None:
            return pending_sc
        pending_or = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_ST_OVERRIDE
        )
        if pending_or is not None:
            return pending_or
        if not child:
            return False
        if not child.school_time_enabled:
            return False
        if getattr(device, "schooltime", None):
            return any(item.enabled for item in device.schooltime)
        if child.school_time_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.school_time_schedule:
                if entry.day == today_idx:
                    return entry.enabled
        return False

    @property
    def native_value(self) -> time | None:
        pending = self.coordinator.get_pending_device_state(
            self._device_id, DEVICE_TODAY_ST_END_VAL_OVERRIDE
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None
        return (self.get_today_schooltime())[-1]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Let the UI know if this is an override or the standard schedule."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        return {
            "is_override_active": any(item.enabled for item in device.schooltime)
            if getattr(device, "schooltime", None)
            else False
        }

    async def async_set_value(self, value: time) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        start = (self.get_today_schooltime())[0]
        api_call = (
            self.coordinator.client.school_time.async_update_school_time_override(
                [target],
                enable=True,
                start=start,
                end=value,
            )
        )
        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_ST_END_VAL_OVERRIDE,
            optimistic_state=value,
            revert_state=self.native_value,
            api_coroutine=api_call,
            error_message="Failed to set school time override",
        )


# class FocusModsDurationEntity(CoordinatorEntity, TimeEntity):
#     """Time entity to select the target clock time when Focus Mode ends."""

#     def __init__(self, coordinator, child_id: str, child_name: str) -> None:
#         """Initialize the time entity."""
#         super().__init__(coordinator)
#         self._child_id = child_id
#         self._child_name = child_name

#         self._attr_name = f"{self._child_name} Focus Mode Duration"
#         self._attr_unique_id = f"familylink_focus_duration_{self._child_id}"
#         self._attr_icon = "mdi:clock-end"

#         # Default end time to 45 mins
#         self._attr_native_value = time(0, 45)

#     @property
#     def device_info(self) -> dict:
#         """Attach this entity specifically to the Child Account Device (not the phone)."""
#         return {
#             "identifiers": {(DOMAIN, self._child_id)},
#             "name": self._child_name,
#         }

#     async def async_set_value(self, value: time) -> None:
#         """Save the selected clock time when changed in the UI."""
#         self._attr_native_value = value
#         self.async_write_ha_state()
