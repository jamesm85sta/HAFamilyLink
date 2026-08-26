import logging
from datetime import time
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    LOGGER_NAME,
    SERVICE_BLOCK_APP,
    SERVICE_MANAGE_BONUS_TIME,
    SERVICE_SET_APP_LIMIT,
    SERVICE_SET_BEDTIME_SCHEDULE,
    SERVICE_SET_DAILY_LIMIT_SCHEDULE,
    SERVICE_SET_SCHOOL_TIME_SCHEDULE,
    SERVICE_UNBLOCK_APP,
    SERVICE_DISMISS_NOTIFICATION,
)
from .coordinator import FamilyLinkDataUpdateCoordinator
from .exceptions import FamilyLinkException
from .helpers import (
    _get_coordinator_for_target,
    async_resolve_account_ids,
    async_resolve_device_ids,
)
from .utils.tools import _verify_admin_service

_LOGGER = logging.getLogger(LOGGER_NAME)


async def handle_dismiss_notification(call):
    notif_id = call.data.get("notification_id")
    device_id = call.data["device_id"]
    coordinator = _get_coordinator_for_target(call.hass, device_id=device_id)

    # Add to the local blocklist
    coordinator.dismissed_ids.add(notif_id)

    # Save to disk so it survives HA restarts
    await coordinator.store.async_save(
        {"dismissed_ids": list(coordinator.dismissed_ids)}
    )

    # Force the UI to update immediately
    coordinator.async_set_updated_data(coordinator.data)


async def handle_unblock_app(call: ServiceCall) -> None:
    """Handle familylink.block_app service."""

    raw_devices = call.data["device_id"]
    app_names = call.data["app_names"]
    clean_names = [str(n).strip() for n in app_names]
    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]

    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)

    await _verify_admin_service(call, coordinator)
    targets = await async_resolve_account_ids(call.hass, coordinator, raw_devices)
    for target in targets:
        child = coordinator.data.family.children.get(target.account_id)
        if child:
            for app in child.apps:
                if app.title in clean_names:
                    app.supervision_setting["hidden"] = False

    coordinator.async_set_updated_data(coordinator.data)
    try:
        # Call your manager directly
        success = await coordinator.client.apps.async_unblock_app(
            targets=targets, app_names=app_names
        )
    except Exception as err:
        # If it crashes, refresh to roll back the UI
        await coordinator.async_request_refresh()
        raise ServiceValidationError(str(err)) from err

    if not success:
        await coordinator.async_request_refresh()
        raise FamilyLinkException("Failed to block apps via Google API.")
    await coordinator.async_request_refresh()


async def handle_set_app_limits(call: ServiceCall) -> None:
    """Handle familylink.block_app service."""
    raw_devices = call.data["device_id"]
    app_names = call.data["app_names"]
    minutes = call.data["minutes"]
    clean_names = [str(n).strip() for n in app_names]
    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]
    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)
    await _verify_admin_service(call, coordinator)

    targets = await async_resolve_account_ids(call.hass, coordinator, raw_devices)
    for target in targets:
        child = coordinator.data.family.children.get(target.account_id)
        if child:
            for app in child.apps:
                if app.title in clean_names:
                    if minutes == -2:
                        # Always Allow
                        app.supervision_setting["alwaysAllowedAppInfo"] = {
                            "alwaysAllowedState": "alwaysAllowedStateEnabled"
                        }
                        app.supervision_setting["usageLimit"] = {"enabled": False}
                    elif minutes == -1 or minutes == 0:
                        # Clear Limits (Normal)
                        app.supervision_setting["alwaysAllowedAppInfo"] = {
                            "alwaysAllowedState": "alwaysAllowedStateDefault"
                        }
                        app.supervision_setting["usageLimit"] = {"enabled": False}
                    else:
                        # Set Specific Time Limit
                        app.supervision_setting["alwaysAllowedAppInfo"] = {
                            "alwaysAllowedState": "alwaysAllowedStateDefault"
                        }
                        app.supervision_setting["usageLimit"] = {
                            "enabled": True,
                            "dailyUsageLimitMins": minutes,
                        }
    coordinator.async_set_updated_data(coordinator.data)
    try:
        # Call your manager directly
        success = await coordinator.client.apps.async_set_app_daily_limit(
            targets=targets, app_names=app_names, minutes=minutes
        )
    except Exception as err:
        # If it crashes, refresh to roll back the UI
        await coordinator.async_request_refresh()
        raise ServiceValidationError(str(err)) from err

    if not success:
        await coordinator.async_request_refresh()
        raise FamilyLinkException("Failed to block apps via Google API.")
    await coordinator.async_request_refresh()


async def handle_block_app(call: ServiceCall) -> None:
    """Handle familylink.block_app service."""
    raw_devices = call.data["device_id"]
    app_names = call.data["app_names"]
    clean_names = [str(n).strip() for n in app_names]
    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]
    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)
    await _verify_admin_service(call, coordinator)

    targets = await async_resolve_account_ids(call.hass, coordinator, raw_devices)
    for target in targets:
        child = coordinator.data.family.children.get(target.account_id)
        if child:
            for app in child.apps:
                # Match by title or package name
                if app.title in clean_names:
                    app.supervision_setting["hidden"] = True

    # Force the UI to instantly reflect the blocked state
    coordinator.async_set_updated_data(coordinator.data)
    try:
        # Call your manager directly
        success = await coordinator.client.apps.async_block_app(
            targets=targets, app_names=app_names
        )

    except Exception as err:
        # If it crashes, refresh to roll back the UI
        await coordinator.async_request_refresh()
        raise ServiceValidationError(str(err)) from err

    if not success:
        await coordinator.async_request_refresh()
        raise FamilyLinkException("Failed to block apps via Google API.")
    await coordinator.async_request_refresh()


async def handle_set_bedtime_schedule(call: ServiceCall) -> None:
    """Handle set_bedtime_schedule service call."""
    raw_devices = call.data["device_id"]
    enabled = call.data.get("enabled", True)
    days = call.data.get("days")
    start = call.data.get("start_time")
    end = call.data.get("end_time")
    apply_today = call.data.get("apply_today", True)

    # 1. Validation: ensure times are paired
    if enabled:
        if (start is None and end is not None) or (start is not None and end is None):
            raise ServiceValidationError(
                "Both 'start_time' and 'end_time' must be provided together when enabling bedtime."
            )
        if start is not None and end is not None and start == end:
            raise ServiceValidationError(
                "Bedtime start time and wake up time cannot be identical."
            )

    # 2. Resolve targets
    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]
    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)
    await _verify_admin_service(call, coordinator)

    targets = await async_resolve_account_ids(call.hass, coordinator, raw_devices)

    # 3. Execution & specific exception mapping
    try:
        success = await coordinator.client.bedtime.async_update_bedtime_schedule(
            targets=targets,
            days=days,
            enabled=enabled,
            start=start,
            end=end,
            apply_today=apply_today,
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    except Exception as err:
        raise FamilyLinkException(f"Error communicating with Google: {err}") from err

    if not success:
        raise FamilyLinkException("Google API rejected the bedtime schedule update.")

    await coordinator.async_request_refresh()


async def handle_set_daily_limit_schedule(call: ServiceCall) -> None:
    """Handle set_daily_limit_schedule service call."""
    raw_devices = call.data["device_id"]
    enabled = call.data.get("enabled", True)
    days = call.data.get("days")
    minutes = call.data.get("minutes")

    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]
    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)
    await _verify_admin_service(call, coordinator)

    targets = await async_resolve_account_ids(call.hass, coordinator, raw_devices)

    try:
        success = (
            await coordinator.client.daily_limits.async_update_daily_limits_schedule(
                targets=targets,
                days=days,
                enabled=enabled,
                minutes=minutes,
            )
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    except Exception as err:
        raise FamilyLinkException(
            f"Failed to update daily limits schedule: {err}"
        ) from err

    if not success:
        raise FamilyLinkException(
            "Google API rejected the daily limit schedule update."
        )

    await coordinator.async_request_refresh()


async def handle_manage_bonus_time(call: ServiceCall) -> None:
    """Handle familylink.manage_bonus_time service."""
    raw_devices = call.data["device_id"]
    action = call.data["action_type"]
    minutes = call.data["minutes"]

    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]
    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)
    await _verify_admin_service(call, coordinator)

    targets = await async_resolve_device_ids(call.hass, coordinator, raw_devices)

    if action == "set" and minutes < 0:
        raise ServiceValidationError(
            "Cannot 'set' a negative bonus time. Use 'adjust' to subtract, or 'cancel'."
        )

    previous_states = {}
    current_time_ms = int(dt_util.utcnow().timestamp() * 1000)

    for target in targets:
        child = coordinator.data.family.children.get(target.account_id)
        if not child or target.device_id not in child.devices:
            continue

        device = child.devices[target.device_id]
        previous_states[target.device_id] = getattr(device, "active_bonus", None)
        current_bonus = getattr(device, "active_bonus", None)

        if action == "cancel":
            device.active_bonus = None
        elif action == "set":
            device.active_bonus = OptimisticBonus(
                timestamp_ms=current_time_ms, bonus_seconds=minutes * 60, is_active=True
            )
        elif action == "adjust":
            existing_seconds = 0
            if current_bonus and current_bonus.is_active:
                elapsed_sec = (current_time_ms - current_bonus.timestamp_ms) / 1000.0
                existing_seconds = max(0, current_bonus.bonus_seconds - elapsed_sec)

            new_total_seconds = max(0, existing_seconds + (minutes * 60))
            if new_total_seconds == 0:
                device.active_bonus = None
            else:
                device.active_bonus = OptimisticBonus(
                    timestamp_ms=current_time_ms,
                    bonus_seconds=int(new_total_seconds),
                    is_active=True,
                )
    coordinator.async_set_updated_data(coordinator.data)

    success = True
    try:
        if action == "set":
            success = await coordinator.client.daily_limits.async_set_time_bonus(
                targets=targets, total_bonus_minutes=minutes
            )

        elif action == "adjust":
            success = await coordinator.client.daily_limits.async_adjust_time_bonus(
                targets=targets, additional_minutes=minutes
            )

        elif action == "cancel":
            success = await coordinator.client.daily_limits.async_cancel_time_bonus(
                targets=targets
            )
    except Exception as err:
        _LOGGER.error("Failed to execute bonus time service call: %s", err)
        success = False

    if not success:
        for target in targets:
            child = coordinator.data.family.children.get(target.account_id)
            if child and target.device_id in child.devices:
                child.devices[target.device_id].active_bonus = previous_states.get(
                    target.device_id
                )
        coordinator.async_set_updated_data(coordinator.data)
        raise HomeAssistantError(
            "Failed to update bonus time on Google Family Link server."
        )

    await coordinator.async_request_refresh()


async def handle_set_school_time_schedule(call: ServiceCall) -> None:
    """Handle set_school_time_schedule service call."""
    raw_devices = call.data["device_id"]
    enabled = call.data.get("enabled", True)
    days = call.data.get("days", [1, 2, 3, 4, 5])
    start = call.data.get("start_time")
    end = call.data.get("end_time")
    break_start = call.data.get("break_start")
    break_end = call.data.get("break_end")
    apply_today = call.data.get("apply_today", True)

    first_dev = raw_devices if isinstance(raw_devices, str) else raw_devices[0]
    coordinator = _get_coordinator_for_target(call.hass, device_id=first_dev)
    await _verify_admin_service(call, coordinator)

    targets = await async_resolve_account_ids(call.hass, coordinator, raw_devices)

    try:
        success = (
            await coordinator.client.school_time.async_update_school_time_schedule(
                targets=targets,
                days=days,
                enabled=enabled,
                start=start,
                end=end,
                break_start=break_start,
                break_end=break_end,
                apply_today=apply_today,
            )
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    except Exception as err:
        raise FamilyLinkException(
            f"Failed to update school time schedule: {err}"
        ) from err

    if not success:
        raise FamilyLinkException(
            "Google API rejected the school time schedule update."
        )

    await coordinator.async_request_refresh()


def cv_time_str(value: Any) -> time:
    """Validate and parse HH:MM or HH:MM:SS string to datetime.time."""
    if isinstance(value, time):
        return value
    if isinstance(value, str):
        parts = value.strip().split(":")
        if len(parts) in (2, 3):
            try:
                hours = int(parts[0])
                minutes = int(parts[1])
                seconds = int(parts[2]) if len(parts) == 3 else 0
                return time(hours, minutes, seconds)
            except ValueError:
                pass
    raise vol.Invalid(f"Expected time string in HH:MM format, got '{value}'")


# Service schemas
SCHEMA_APP_CONTROL = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("app_names"): vol.All(cv.ensure_list, [cv.string]),
    }
)

SCHEMA_SET_APP_LIMIT = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("app_names"): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("minutes"): vol.All(vol.Coerce(int), vol.Range(min=-2, max=1440)),
    }
)
SCHEMA_SET_BEDTIME_SCHEDULE = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("enabled"): cv.boolean,
        vol.Optional("days"): vol.All(
            cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=1, max=7))]
        ),
        vol.Optional("start_time"): cv_time_str,
        vol.Optional("end_time"): cv_time_str,
        vol.Optional("apply_today", default=True): cv.boolean,
    }
)

SCHEMA_SET_DAILY_LIMIT_SCHEDULE = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("enabled"): cv.boolean,
        vol.Optional("days"): vol.All(
            cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=1, max=7))]
        ),
        vol.Optional("minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
    }
)

SCHEMA_SET_SCHOOL_TIME_SCHEDULE = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("enabled"): cv.boolean,
        vol.Optional("days", default=[1, 2, 3, 4, 5]): vol.All(
            cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=1, max=7))]
        ),
        vol.Optional("start_time"): cv_time_str,
        vol.Optional("end_time"): cv_time_str,
        vol.Optional("break_start"): cv_time_str,
        vol.Optional("break_end"): cv_time_str,
        vol.Optional("apply_today", default=True): cv.boolean,
    }
)
SCHEMA_MANAGE_BONUS_TIME = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("action_type"): vol.In(["set", "adjust", "cancel"]),
        vol.Optional("minutes", default=15): vol.All(
            vol.Coerce(int), vol.Range(min=-1440, max=1440)
        ),
    }
)
SCHEMA_DISMISS_NOTIFICATION = vol.Schema(
    {
        vol.Required("device_id"): vol.Any(cv.string, [cv.string]),
        vol.Required("notification_id"): vol.Any(cv.string, [cv.string]),
    }
)

services = [
    (
        SERVICE_DISMISS_NOTIFICATION,
        handle_dismiss_notification,
        SCHEMA_DISMISS_NOTIFICATION,
    ),
    (SERVICE_MANAGE_BONUS_TIME, handle_manage_bonus_time, SCHEMA_MANAGE_BONUS_TIME),
    (SERVICE_BLOCK_APP, handle_block_app, SCHEMA_APP_CONTROL),
    (SERVICE_UNBLOCK_APP, handle_unblock_app, SCHEMA_APP_CONTROL),
    (SERVICE_SET_APP_LIMIT, handle_set_app_limits, SCHEMA_SET_APP_LIMIT),
    (
        SERVICE_SET_BEDTIME_SCHEDULE,
        handle_set_bedtime_schedule,
        SCHEMA_SET_BEDTIME_SCHEDULE,
    ),
    (
        SERVICE_SET_DAILY_LIMIT_SCHEDULE,
        handle_set_daily_limit_schedule,
        SCHEMA_SET_DAILY_LIMIT_SCHEDULE,
    ),
    (
        SERVICE_SET_SCHOOL_TIME_SCHEDULE,
        handle_set_school_time_schedule,
        SCHEMA_SET_SCHOOL_TIME_SCHEDULE,
    ),
]


async def async_setup_services(
    hass: HomeAssistant, coordinator: FamilyLinkDataUpdateCoordinator
) -> None:
    """Set up services for Family Link."""

    for service_name, handler, schema in services:
        if not hass.services.has_service(DOMAIN, service_name):
            hass.services.async_register(DOMAIN, service_name, handler, schema=schema)

    _LOGGER.debug("Family Link services registered")


async def async_unload_services(hass: HomeAssistant) -> None:
    """Unload all Family Link services when the last entry unloads."""
    for service_name, _, _ in services:
        hass.services.async_remove(DOMAIN, service_name)
    _LOGGER.debug("Family Link services unregistered")


class OptimisticBonus:
    """Temporary representation of an active bonus for optimistic UI updates."""

    def __init__(self, timestamp_ms: int, bonus_seconds: int, is_active: bool):
        self.timestamp_ms = timestamp_ms
        self.bonus_seconds = bonus_seconds
        self.is_active = is_active

    @property
    def remaining_time(self) -> int:
        return int(self.bonus_seconds // 60)
