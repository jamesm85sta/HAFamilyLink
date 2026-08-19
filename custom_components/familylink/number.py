from .client.models import FamilyLinkTarget

from .coordinator import FamilyLinkDataUpdateCoordinator
from homeassistant.config_entries import ConfigEntry

from homeassistant.components.number import NumberEntity, NumberDeviceClass, NumberMode
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from .client.capabilities import CAPABILITY_TODAY_ONLY_OVERRIDES
from .utils.tools import _verify_admin
from typing import Any
from .const import DOMAIN, LOGGER_NAME, CHILD_DAILY_LIMIT_SCHEDULE
import logging
from homeassistant.util import dt as dt_util


_LOGGER = logging.getLogger(LOGGER_NAME)
DEVICE_TODAY_DL_VAL_OVERRIDE = "device_today_daily_limit_override_value"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []

    for child in coordinator.data.family.children.values() if coordinator.data else []:
        child_id = child.id
        child_name = child.first_name
        child_capabilities = set()

        for device in child.devices.values():
            capabilities = device.capabilities
            child_capabilities.update(capabilities)
            if CAPABILITY_TODAY_ONLY_OVERRIDES in capabilities:
                entities.append(DailyLimitDeviceNumber(coordinator, child, device))
        async_add_entities(entities, update_before_add=True)


class BonusTime(FamilyLinkDeviceEntity, NumberEntity):
    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        device: str,
        child_id: str,
        child_name: str,
    ):
        super().__init__(coordinator, device, child_id, child_name)
        self.mode = "slider"
        self.native_max_value = 120
        self.native_min_value = 0
        self.native_step = 10
        self.native_unit_of_measurement = "minutes"

    async def set_native_value(self, value: float) -> None:
        await _verify_admin(self)
        target = FamilyLinkTarget(self._child_id, self._device_id)
        success = await self.coordinator.client.daily_limits.async_set_time_bonus(
            [target], int(value)
        )
        self.value = 0
        if not success:
            _LOGGER.error("Failed to add bonus time %s", self._device_name)

        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()


class DailyLimitDeviceNumber(FamilyLinkDeviceEntity, NumberEntity):
    """Slider to set today's device-specific limit override."""

    _attr_icon = "mdi:timer-cog-outline"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 0
    _attr_native_max_value = 480  # 8 hours
    _attr_native_step = 5
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, child, device):
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_name = f"{device.name} Daily Limit Today Minutes:"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_daily_limit_number"

    def _get_today_schedule_minutes(self, child):
        """Helper to find today's normal scheduled minutes."""
        if not child.daily_limits_schedule:
            return None
        today_idx = dt_util.now().isoweekday()

        for entry in child.daily_limits_schedule:
            if entry.day == today_idx:
                return entry.minutes
        return None

    @property
    def available(self) -> bool:
        """Lock if the child's global limits are turned off!"""
        pending = self.coordinator.get_pending_child_state(
            self._child_id, CHILD_DAILY_LIMIT_SCHEDULE
        )
        if pending is not None:
            return pending

        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child:
            return False
        if not child.daily_limits_enabled:
            return False
        if getattr(device, "daily_limit_today", None):
            return device.daily_limit_today.enabled
        if child.daily_limits_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.daily_limits_schedule:
                if entry.day == today_idx:
                    return entry.enable
        return False

    @property
    def native_value(self) -> float | None:
        """Return today's limit (Override if exists, else Schedule fallback)."""
        pending = self.coordinator.get_pending_device_state(
            self._device_id,
            DEVICE_TODAY_DL_VAL_OVERRIDE,  # Use a new constant here
        )
        if pending is not None:
            return pending
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None
        return self.get_today_target_minutes()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Let the UI know if this is an override or the standard schedule."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        return {"is_override_active": device.daily_limit_today.enabled}

    async def async_set_native_value(self, value: float) -> None:
        """Immediately set the override when the user hits Enter."""

        target = FamilyLinkTarget(self._child_id, self._device_id)
        api_call = (
            self.coordinator.client.daily_limits.async_set_today_daily_limit_override(
                [target], minutes=int(value), enabled=True
            )
        )
        await self.async_execute_device_action(
            is_admin_func=True,
            pending_key=DEVICE_TODAY_DL_VAL_OVERRIDE,
            optimistic_state=value,
            revert_state=self.native_value,
            api_coroutine=api_call,
            error_message="Failed to set daily limit override",
        )
