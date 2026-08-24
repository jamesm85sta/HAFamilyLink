"""Switch platform for Google Family Link integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .client.models import Device, FamilyLinkTarget
from .const import (
    ALWAYS_ALLOW_APPS_DOWN_TIME,
    ALWAYS_ALLOW_APPS_SCHOOL_TIME,
    CHILD_BEDTIME_SCHEDULE,
    CHILD_DAILY_LIMIT_SCHEDULE,
    CHILD_SCHOOLTIME_SCHEDULE,
    DEVICE_LOCK_ACTION,
    DEVICE_TODAY_BT_OVERRIDE,
    DEVICE_TODAY_DL_OVERRIDE,
    DEVICE_TODAY_ST_OVERRIDE,
    DOMAIN,
    LOGGER_NAME,
)
from .coordinator import FamilyLinkDataUpdateCoordinator
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity
from .utils.tools import _verify_admin

_LOGGER = logging.getLogger(LOGGER_NAME)

from .client.capabilities import (
    CAPABILITY_ALWAYS_ALLOWED_APPS,
    CAPABILITY_TODAY_ONLY_OVERRIDES,
    is_action_supported,
)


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
        child_capabilities = set()
        for device in child.devices.values():
            capabilities = device.capabilities
            child_capabilities.update(capabilities)
            if is_action_supported(
                capabilities, coordinator.client.devices.async_toggle_device_lock
            ):
                entities.append(
                    FamilyLinkDeviceLock(
                        coordinator, device, child_id, child.first_name
                    )
                )

            if CAPABILITY_TODAY_ONLY_OVERRIDES in capabilities:
                entities.append(DailyLimitDeviceTodaySwitch(coordinator, child, device))
                entities.append(BedtimeDeviceTodaySwitch(coordinator, child, device))
                entities.append(SchoolTimeDeviceTodaySwitch(coordinator, child, device))
        if is_action_supported(
            child_capabilities, coordinator.client.devices.async_toggle_device_lock
        ):
            entities.append(FamilyLinkChildMasterLock(coordinator, child))

        # Create time limit control switches for this child
        entities.append(FamilyLinkDailyLimitSwitch(coordinator, child))
        if is_action_supported(
            child_capabilities,
            coordinator.client.bedtime.async_toggle_bedtime_weekly_schedule,
        ):
            entities.append(FamilyLinkBedtimeSwitch(coordinator, child))
        if is_action_supported(
            child_capabilities,
            coordinator.client.school_time.async_toggle_school_time_weekly_schedule,
        ):
            entities.append(FamilyLinkSchoolTimeSwitch(coordinator, child))
        if CAPABILITY_ALWAYS_ALLOWED_APPS in child_capabilities:
            entities.append(FamilyLinkAlwaysAllowDT(coordinator, child))
            entities.append(FamilyLinkAlwaysAllowST(coordinator, child))
        # Create time limit control switches for this child

        # entities.append(FamilyLinkFocusSwitch(coordinator, child))
        # Create device lock/unlock switches for each device

    _LOGGER.debug("Created %d total switch entities", len(entities))
    async_add_entities(entities, update_before_add=True)


class FamilyLinkChildMasterLock(FamilyLinkAccountEntity, SwitchEntity):
    """Master switch to lock/unlock all of a child's devices simultaneously."""

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the master lock switch."""
        super().__init__(coordinator, child.id, child.first_name)

        self._attr_name = None
        self._attr_unique_id = f"{DOMAIN}_{child.id}_master_lock"
        self._attr_icon = "mdi:lock-alert"

    @property
    def is_on(self) -> bool:
        """Return True if ANY capable device is currently unlocked (usable)."""
        if not (self.coordinator.data and self.coordinator.data.family):
            return False

        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not child.devices:
            return False

        capable_devices = [
            d
            for d in child.devices.values()
            if is_action_supported(
                d.capabilities,
                self.coordinator.client.devices.async_toggle_device_lock,
            )
        ]
        if not capable_devices:
            return False
        for device in capable_devices:
            # Check the optimistic pending state first!
            pending = self.coordinator.get_pending_device_state(
                device.id, DEVICE_LOCK_ACTION
            )
            # Pending is True when the UI switch should be ON (unlocked)
            if pending is not None:
                if pending:
                    return True
            # Fall back to the actual API state if no pending state exists
            elif not device.is_locked:
                return True
        return False

    @property
    def icon(self) -> str:
        """Return dynamic icon based on device state."""
        if not self.is_on:
            return "mdi:shield-lock"
        return "mdi:shield-lock-open"

    async def toggle(self, is_locked: bool) -> None:
        await _verify_admin(self)
        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not child.devices:
            return
        targets = []
        for device in child.devices.values():
            if is_action_supported(
                device.capabilities,
                self.coordinator.client.devices.async_toggle_device_lock,
            ):
                targets.append(FamilyLinkTarget(self._child_id, device.id))
                # INVERT the logic for the UI: if we are locking (True), the UI pending state is OFF (False)
                self.coordinator.set_pending_device_state(
                    device.id, DEVICE_LOCK_ACTION, not is_locked
                )
        if not targets:
            _LOGGER.warning("No capable devices found to lock for %s", self._child_name)
            return

        self.coordinator.async_set_updated_data(self.coordinator.data)

        success = await self.coordinator.client.devices.async_toggle_device_lock(
            targets, is_locked
        )

        # Manually revert all device states if the API call fails
        if not success:
            _LOGGER.error("Failed to toggle master lock for %s", self._child_name)
            for target in targets:
                self.coordinator.set_pending_device_state(
                    target.device_id, DEVICE_LOCK_ACTION, is_locked
                )
            self.coordinator.async_set_updated_data(self.coordinator.data)

        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.toggle(False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.toggle(True)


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
        self._attr_name = None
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

        if self.coordinator.data and self.coordinator.data.family:
            child = self.coordinator.data.family.children.get(self._child_id)
            if child and device_id in child.devices:
                return not child.devices[device_id].is_locked
        return True

    @property
    def icon(self) -> str:
        """Return dynamic icon based on device state."""
        if not self.is_on:
            return "mdi:cellphone-lock"
        return "mdi:cellphone"  # Normal/usable

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        api_call = self.coordinator.client.devices.async_toggle_device_lock(
            [target], state
        )
        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_LOCK_ACTION,
            optimistic_state=not state,
            revert_state=state,
            api_coroutine=api_call,
            error_message="Failed to toggle device lock state",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(True)


class FamilyLinkBedtimeSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Representation of bedtime (downtime) control as a switch."""

    _attr_translation_key = "switch_bedtime_schedule"

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child.id, child.first_name)

        self._attr_unique_id = f"{DOMAIN}_{child.id}_bedtime"
        # self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if bedtime is enabled for today.

        Reads the effective state from appliedTimeLimits rather than the
        weekly revision, so that daily overrides (issue #114) are honored.
        Falls back to the weekly revision if the today-effective field is
        not populated (e.g. first refresh before appliedTimeLimits returns).
        """
        # Check for pending state first (takes precedence for 5 seconds after change)
        pending = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_BEDTIME_SCHEDULE
        )
        if pending is not None:
            return pending

        if self.coordinator.data and self.coordinator.data.family:
            child = self.coordinator.data.family.children.get(self._child_id)
            return child.bedtime_enabled
        return False

    @property
    def icon(self) -> str:
        """Return the icon for the switch."""
        return "mdi:sleep" if self.is_on else "mdi:sleep-off"

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id)
        api_call = self.coordinator.client.bedtime.async_toggle_bedtime_weekly_schedule(
            [target], state
        )

        await self.async_execute_child_action(
            is_admin_func=True,
            pending_key=CHILD_BEDTIME_SCHEDULE,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="failed to enable/disable bedtime schedule",
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes = super().extra_state_attributes
        child = self.coordinator.data.family.children.get(self._child_id)

        if child and child.bedtime_schedule:
            attributes["bedtime_schedule"] = [
                {
                    "day": entry.day,
                    "start": str(entry.start),
                    "end": str(entry.end),
                    "enabled": entry.enabled,
                }
                for entry in child.bedtime_schedule
            ]
        return attributes

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)


class FamilyLinkSchoolTimeSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Representation of school time (evening limit) control as a switch."""

    _attr_translation_key = "switch_school_time_schedule"

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_school_time"
        # self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if school time is enabled for today.

        Reads the effective state from appliedTimeLimits rather than the
        weekly revision, so that daily overrides (issue #114) are honored.
        Falls back to the weekly revision if the today-effective field is
        not populated.
        """
        # Check for pending state first (takes precedence for 5 seconds after change)
        pending_state = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_SCHOOLTIME_SCHEDULE
        )
        if pending_state is not None:
            return pending_state
        if self.coordinator.data and self.coordinator.data.family:
            child = self.coordinator.data.family.children.get(self._child_id)
            return child.school_time_enabled
        return False

    @property
    def icon(self) -> str:
        """Return the icon for the switch."""
        return "mdi:school" if self.is_on else "mdi:school-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes = super().extra_state_attributes
        child = self.coordinator.data.family.children.get(self._child_id)

        if child and child.school_time_schedule:
            attributes["school_time_schedule"] = [
                {
                    "day": entry.day,
                    "start": str(entry.start),
                    "end": str(entry.end),
                    "enabled": entry.enabled,
                }
                for entry in child.school_time_schedule
            ]
        return attributes

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id)
        api_call = self.coordinator.client.school_time.async_toggle_school_time_weekly_schedule(
            [target], state
        )
        await self.async_execute_child_action(
            is_admin_func=True,
            pending_key=CHILD_SCHOOLTIME_SCHEDULE,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to enable/disable school time schedule.",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)


class FamilyLinkDailyLimitSwitch(FamilyLinkAccountEntity, SwitchEntity):
    """Representation of daily limit control as a switch."""

    _attr_translation_key = "switch_daily_limit_schedule"

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child.id, child.first_name)

        self._attr_unique_id = f"{DOMAIN}_{child.id}_daily_limit"
        # self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True if daily limit is enabled."""
        # Check for pending state first (takes precedence for 5 seconds after change)
        pending = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_DAILY_LIMIT_SCHEDULE
        )
        if pending is not None:
            return pending

        if self.coordinator.data and self.coordinator.data.family:
            child = self.coordinator.data.family.children.get(self._child_id)
            return child.daily_limits_enabled
        return False

    @property
    def icon(self) -> str:
        """Return the icon for the switch."""
        return "mdi:timer" if self.is_on else "mdi:timer-off"

    async def mytoggle(self, state: bool) -> None:

        target = FamilyLinkTarget(self._child_id)
        api_call = (
            self.coordinator.client.daily_limits.async_toggle_daily_limits_schedule(
                targets=[target], enable=state
            )
        )
        await self.async_execute_child_action(
            is_admin_func=True,
            pending_key=CHILD_DAILY_LIMIT_SCHEDULE,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to toggle Daily limit schedule.",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes = super().extra_state_attributes

        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not child.daily_limits_schedule:
            return attributes
        schedule_list = [
            {"day": entry.day, "minutes": entry.minutes, "enabled": entry.enabled}
            for entry in child.daily_limits_schedule
        ]
        attributes["daily_limit_schedule"] = schedule_list
        return attributes


# class FamilyLinkFocusSwitch(FamilyLinkAccountEntity, SwitchEntity):
#     """Master Switch for controlling and enforcing Focus Mode."""

#     def __init__(
#         self,
#         coordinator: FamilyLinkDataUpdateCoordinator,
#         child_id: str,
#         child_name: str,
#     ) -> None:
#         """Initialize the switch entity."""
#         super().__init__(coordinator, child_id, child_name)

#         self._attr_unique_id = f"familylink_focus_mode_master_{self._child_id}"
#         self._attr_entity_category = EntityCategory.CONFIG

#     @property
#     def icon(self) -> str:
#         return "mdi:brain" if self.is_on else "mdi:brain-off"

#     @property
#     def is_on(self) -> bool:
#         """Return True if Focus mode is currently active."""
#         focus_data = self.coordinator.data.get("focus_mode", {}).get(self._child_id, {})
#         return focus_data.get("is_active", False)

#     async def async_turn_on(self, **kwargs: Any) -> None:
#         await _verify_admin(self)
#         """Turn on focus mode indefinitely (Parent Lock)."""
#         if self.coordinator.client is None:
#             _LOGGER.error("Cannot enable focus mode: client not connected")
#             return
#         _LOGGER.info("Enabling Focus Mode (Master Switch) for %s", self._child_name)

#         await self.coordinator.client.async_set_focus_mode(
#             enable=True,
#             account_id=self._child_id,
#             whitelist=None,
#             is_parent_request=True,
#             end_time=None,
#         )
#         await self.coordinator.async_request_refresh()
#         self.async_write_ha_state()

#     async def async_turn_off(self, **kwargs: Any) -> None:
#         await _verify_admin(self)
#         """Turn off focus mode."""
#         _LOGGER.info("Disabling Focus Mode for %s", self._child_name)
#         await self.coordinator.client.async_set_focus_mode(
#             enable=False,
#             account_id=self._child_id,
#             whitelist=None,
#             is_parent_request=True,
#             end_time=None,
#         )
#         await self.coordinator.async_request_refresh()
#         self.async_write_ha_state()

#     @property
#     def extra_state_attributes(self) -> dict[str, Any]:
#         """Expose hidden details to the Home Assistant UI."""
#         attributes = dict(super().extra_state_attributes or {})
#         focus_data = self.coordinator.data.get("focus_mode", {}).get(self._child_id, {})
#         additional_attributes = {
#             "parental_lock": focus_data.get("parental_lock", False),
#             "locked_by": "Parent" if focus_data.get("parental_lock") else "Child",
#             "end_time": focus_data.get("end_time"),
#         }
#         attributes.update(additional_attributes)
#         return attributes


class DailyLimitDeviceTodaySwitch(FamilyLinkDeviceEntity, SwitchEntity):
    """Switch to toggle whether a limit is enforced today."""

    _attr_translation_key = "switch_daily_limit_today"

    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{device.id}_enforce_daily_limit_today"
        )

    @property
    def icon(self) -> str:
        return "mdi:timer-star" if self.is_on else "mdi:timer-outline"

    @property
    def available(self):
        child = self.coordinator.data.family.children.get(self._child_id)
        pending = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_DAILY_LIMIT_SCHEDULE
        )
        if pending is not None:
            return pending

        if not child:
            return False
        if not child.daily_limits_enabled:
            return False
        return child.daily_limits_enabled

    @property
    def is_on(self) -> bool:
        """Check if today's limit is actively enforced."""
        pending = self.coordinator.get_pending_device_state(
            self._device_id,
            DEVICE_TODAY_DL_OVERRIDE,  # Use a new constant here
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device:
            return False

        if not child.daily_limits_enabled:
            return False

        if getattr(device, "daily_limit_today", None):
            return device.daily_limit_today.enabled

        if child.daily_limits_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.daily_limits_schedule:
                if entry.day == today_idx:
                    return entry.enabled

        return False

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        api_call = (
            self.coordinator.client.daily_limits.async_set_today_daily_limit_override(
                [target], minutes=self.get_today_daily_limit(), enabled=state
            )
        )

        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_DL_OVERRIDE,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to toggle today's limit override",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)


class BedtimeDeviceTodaySwitch(FamilyLinkDeviceEntity, SwitchEntity):
    """Switch to toggle whether a limit is enforced today."""

    _attr_translation_key = "switch_bedtime_today"

    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_enforce_bedtime_today"

    @property
    def icon(self) -> str:
        return "mdi:bed-clock" if self.is_on else "mdi:bed-outline"

    @property
    def available(self):
        child = self.coordinator.data.family.children.get(self._child_id)
        pending = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_BEDTIME_SCHEDULE
        )
        if pending is not None:
            return pending
        if not child:
            return False
        if not child.bedtime_enabled:
            return False
        return child.bedtime_enabled

    @property
    def is_on(self) -> bool:
        """Check if today's limit is actively enforced."""
        pending = self.coordinator.get_pending_device_state(
            self._device_id,
            DEVICE_TODAY_BT_OVERRIDE,
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device:
            return False

        if not child.bedtime_enabled:
            return False

        if getattr(device, "bedtime", None):
            return any(entry.enabled for entry in device.bedtime)

        if child.bedtime_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.bedtime_schedule:
                if entry.day == today_idx:
                    return entry.enabled

        return False

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        times = self.get_today_bedtime()
        api_call = self.coordinator.client.bedtime.async_update_bedtime_override(
            [target],
            enable=state,
            start=times[0],
            end=times[1],
        )

        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_BT_OVERRIDE,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to toggle today's limit override",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)


class SchoolTimeDeviceTodaySwitch(FamilyLinkDeviceEntity, SwitchEntity):
    """Switch to toggle whether a limit is enforced today."""

    _attr_translation_key = "switch_school_time_today"

    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{device.id}_enforce_school_time_today"
        )

    @property
    def icon(self) -> str:
        return "mdi:calendar-clock" if self.is_on else "mdi:calendar-remove"

    @property
    def available(self):
        child = self.coordinator.data.family.children.get(self._child_id)
        pending = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_SCHOOLTIME_SCHEDULE
        )
        if pending is not None:
            return pending
        if not child:
            return False
        if not child.school_time_enabled:
            return False
        return child.school_time_enabled

    @property
    def is_on(self) -> bool:
        """Check if today's limit is actively enforced."""
        pending = self.coordinator.get_pending_device_state(
            self._device_id,
            DEVICE_TODAY_ST_OVERRIDE,
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device:
            return False

        if getattr(device, "schooltime", None):
            enabled = any(item.enabled for item in device.schooltime)
            return enabled and child.school_time_enabled

        return child.school_time_enabled

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id, self._device_id)
        times = self.get_today_schooltime()
        start, end = None, None
        if times:
            start = times[0]
            end = times[-1]
        api_call = (
            self.coordinator.client.school_time.async_update_school_time_override(
                [target],
                enable=state,
                start=start,
                end=end,
            )
        )

        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_ST_OVERRIDE,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to toggle today's limit override",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)


# ####PLACE HOLDER FOR ALWAYS ALLOW SWITCHES:@property


class FamilyLinkAlwaysAllowST(FamilyLinkAccountEntity, SwitchEntity):
    """Allow always allow apps in schooltime"""

    _attr_translation_key = "always_allow_apps_in_school_time"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_always_allow_apps_in_school_time"

    @property
    def icon(self) -> str:
        return "mdi:shield-star" if self.is_on else "mdi:shield-star-outline"

    @property
    def is_on(self) -> bool:
        """Return True if device is locked."""

        pending = self.coordinator.get_pending_child_state(
            self._child_id, ALWAYS_ALLOW_APPS_SCHOOL_TIME
        )
        if pending is not None:
            return pending

        if self.coordinator.data and self.coordinator.data.family:
            child = self.coordinator.data.family.children.get(self._child_id)
            if child:
                return child.always_allow_schooltime
        return False

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id, None)
        api_call = self.coordinator.client.apps.async_allow_always_apps_in_schooltime(
            [target], state
        )
        await self.async_execute_child_action(
            is_admin_func=True,
            pending_key=ALWAYS_ALLOW_APPS_SCHOOL_TIME,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to toggle app controls",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)


class FamilyLinkAlwaysAllowDT(FamilyLinkAccountEntity, SwitchEntity):
    """Allow always allow apps in schooltime"""

    _attr_translation_key = "always_allow_apps_in_down_time"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_always_allow_apps_in_down_time"

    @property
    def icon(self) -> str:
        return "mdi:shield-star" if self.is_on else "mdi:shield-star-outline"

    @property
    def is_on(self) -> bool:
        """Return True if device is locked."""

        pending = self.coordinator.get_pending_child_state(
            self._child_id, ALWAYS_ALLOW_APPS_DOWN_TIME
        )
        if pending is not None:
            return pending

        if self.coordinator.data and self.coordinator.data.family:
            child = self.coordinator.data.family.children.get(self._child_id)
            if child:
                return child.always_allow_downtime
        return False

    async def mytoggle(self, state: bool) -> None:
        target = FamilyLinkTarget(self._child_id, None)
        api_call = self.coordinator.client.apps.async_allow_always_apps_in_downtime(
            [target], state
        )
        await self.async_execute_child_action(
            is_admin_func=True,
            pending_key=ALWAYS_ALLOW_APPS_DOWN_TIME,
            optimistic_state=state,
            revert_state=not state,
            api_coroutine=api_call,
            error_message="Failed to toggle app controls",
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.mytoggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.mytoggle(False)
