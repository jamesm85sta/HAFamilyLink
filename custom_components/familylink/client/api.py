"""API client for Google Family Link integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.familylink.const import (
    CONF_ENABLE_LOCATION_TRACKING,
    LOGGER_NAME,
)

from .AppUsageManager import AppUsageManager
from .device_manager import DeviceManager
from .notifications import NotificationManager
from .family_link_http_client import FamilyLinkHTTPClient
from .family_manager import FamilyManager
from .models import (
    Child,
    Device,
    DeviceStatus,
    FamilyStatus,
    Location,
    Parent,
    ScreenTime,
    TimeLimits,
)
from .restrictions import (
    BedtimeManager,
    DailyLimitManager,
    SchoolTimeManager,
    SlotResolver,
)

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyLinkClient:
    """Facade class for interacting with Google Family Link API."""

    def __init__(self, hass: HomeAssistant, config: ConfigEntry) -> None:
        """Initialize the Family Link client."""

        self.hass = hass
        self.config = config
        # account_id -> (fetched_at, raw timeLimit response) for weekly slot ids
        self._weekly_slot_cache: dict[str, tuple[float, Any]] = {}

        self.http_client = FamilyLinkHTTPClient(hass, config)
        self.family_manager = FamilyManager(self.http_client)
        self.device_manager = DeviceManager(self.http_client, self.family_manager)
        self.app_manager = AppUsageManager(
            self.hass, self.http_client, self.family_manager
        )
        self.notif_manager = NotificationManager(
            hass, self.http_client, self.family_manager
        )

        self.slot_manager = SlotResolver(self.http_client, self.family_manager)
        self.bedtime_manager = BedtimeManager(
            hass, self.http_client, self.family_manager
        )
        self.school_time_manager = SchoolTimeManager(
            hass, self.http_client, self.family_manager
        )
        self.daily_limit_manager = DailyLimitManager(
            hass, self.http_client, self.family_manager, self.slot_manager
        )
        self.location_tracking_enabled = self.config.options.get(
            CONF_ENABLE_LOCATION_TRACKING,
            config.data.get(CONF_ENABLE_LOCATION_TRACKING, False),
        )

    async def async_get_family_state(self) -> FamilyStatus:
        """Fetch and aggregate the entire family ecosystem state into strong models."""

        # 1. Fetch parents and supervised children via FamilyManager
        supervised_children_raw = (
            await self.family_manager.async_get_all_supervised_children()
        )
        parents_raw = await self.family_manager.async_get_parents()

        parents = [
            Parent(id=p["id"], name=p["name"], email=p.get("email"))
            for p in parents_raw
        ]

        children = []

        # 2. Iterate through children and gather their specific subsystem data
        for child_info in supervised_children_raw:
            child_id = child_info["id"]
            child_name = child_info["name"]

            # Fetch apps and usage data (which includes raw device info)
            apps_usage_data = await self.app_manager.async_get_apps_and_usage(child_id)

            # Compute daily screen time using the already-fetched apps data
            # screen_time_raw = await self.app_manager.async_get_daily_screen_time(
            #    account_id=child_id
            # )
            from datetime import datetime

            screen_time = (
                ScreenTime(
                    date=datetime.now(),  # screen_time_raw.start_date,
                    total_seconds=20,  # screen_time_raw.total_seconds,
                    formatted_time="HOLDING WHILST THIS IS STRIPPED OUT!",
                    app_breakdown={},  # screen_time_raw.app_breakdown,
                )
                if True  # screen_time_raw
                else None
            )

            # Fetch time limit configurations & applied limits
            time_limit_config = await self.slot_manager.async_get_time_limit(
                account_id=child_id
            )
            applied_limits = await self.slot_manager.async_get_applied_time_limits(
                account_id=child_id
            )

            device_lock_states = applied_limits.get("device_lock_states", {})
            devices_time_data = applied_limits.get("devices", {})

            # Resolve bedtime/schooltime effective states
            bedtime_today = (
                time_limit_config.get("bedtime_enabled_today")
                if time_limit_config.get("bedtime_enabled_today") is not None
                else applied_limits.get("bedtime_enabled_today", False)
            )

            school_time_today = applied_limits.get("schooltime_enabled_today", False)

            time_limits = TimeLimits(
                bedtime_enabled=time_limit_config.get("bedtime_enabled", False),
                bedtime_enabled_today=bedtime_today,
                bedtime_schedule=time_limit_config.get("bedtime_schedule"),
                school_time_enabled=time_limit_config.get("school_time_enabled", False),
                school_time_enabled_today=school_time_today,
                school_time_schedule=time_limit_config.get("school_time_schedule"),
            )

            # Build Device objects
            devices = []
            for dev_info in apps_usage_data.get("deviceInfo", []):
                dev_id = dev_info.get("deviceId")
                display_info = dev_info.get("displayInfo", {})

                # Determine lock status from applied limits
                is_locked = device_lock_states.get(dev_id, False)
                status = DeviceStatus.LOCKED if is_locked else DeviceStatus.UNLOCKED

                device = Device(
                    id=dev_id,
                    name=display_info.get("friendlyName", "Unknown Device"),
                    status=status,
                    device_type=display_info.get("model", "Unknown"),
                )
                devices.append(device)

            # Fetch location (if enabled)
            location = None
            if (
                self.location_tracking_enabled
            ):  # Pass or check your tracking config flag
                loc_raw = await self.device_manager.async_get_location(
                    account_id=child_id
                )
                if loc_raw:
                    # Resolve source device name internally
                    source_dev_id = loc_raw.get("source_device_id")
                    source_dev_name = next(
                        (d.name for d in devices if d.id == source_dev_id), None
                    )
                    location = Location(
                        latitude=loc_raw.get("latitude"),
                        longitude=loc_raw.get("longitude"),
                        place_name=loc_raw.get("place_name"),
                        source_device_id=source_dev_id,
                        source_device_name=source_dev_name,
                    )

            # Assemble the Child model
            child = Child(
                id=child_id,
                name=child_name,
                devices=devices,
                screen_time=screen_time,
                time_limits=time_limits,
                location=location,
            )
            children.append(child)

        return FamilyStatus(parents=parents, children=children)

    # ==========================================
    # FAMILY MANAGER PASS-THROUGHS
    # ==========================================

    async def async_is_valid_child(self, account_id: str) -> bool:
        """Quickly verify if a given account ID belongs to a supervised child."""
        return await self.family_manager.async_is_valid_child(account_id)

    # ==========================================
    # DAILY LIMIT MANAGER PASS-THROUGHS
    # ==========================================

    async def async_enable_daily_limit(self, device_ids: str | list[str]) -> bool:
        """Enable the standard daily time limit policy."""
        return await self.daily_limit_manager.async_enable_daily_limit(device_ids)

    async def async_disable_daily_limit(self, device_ids: str | list[str]) -> bool:
        """Disable the standard daily time limit policy."""
        return await self.daily_limit_manager.async_disable_daily_limit(device_ids)

    async def async_set_today_daily_limit_override(
        self,
        enabled: bool,
        device_ids: str | list[str],
        minutes: int = 0,
    ) -> bool:
        """Create a 'Today Only' override for a specific device's daily limit."""
        return await self.daily_limit_manager.async_set_today_daily_limit_override(
            enabled, device_ids, minutes
        )

    async def async_set_weekly_daily_limit(
        self,
        device_ids: str | list[str],
        days: list[int],
        enabled: bool,
        minutes: int | None = None,
    ) -> bool:
        """Update the permanent weekly policy for daily limits."""
        return await self.daily_limit_manager.async_set_weekly_daily_limits(
            device_ids, days, enabled, minutes
        )

    async def async_set_time_bonus(
        self, device_ids: str | list[str], total_bonus_minutes: int = 30
    ) -> bool:
        """Set an absolute amount of bonus time for a device."""
        return await self.daily_limit_manager.async_set_time_bonus(
            device_ids, total_bonus_minutes
        )

    async def async_add_time_bonus(
        self, additional_minutes: int, device_ids: str | list[str]
    ) -> bool:
        """Add additional bonus time incrementally to an existing active bonus."""
        return await self.daily_limit_manager.async_add_time_bonus(
            additional_minutes, device_ids
        )

    async def async_cancel_time_bonus(self, device_ids: str | list[str]) -> bool:
        """Cancel and revoke any active bonus time for the specified devices."""
        return await self.daily_limit_manager.async_cancel_time_bonus(device_ids)

    async def async_get_active_bonus_info(
        self, target_device_id: str
    ) -> dict[str, Any] | None:
        """Locate the most recent active bonus time grant for a device from the cache."""
        return await self.daily_limit_manager.async_get_active_bonus_info(
            target_device_id
        )

    # ==========================================
    # END
    # ==========================================

    # pass though functions - Devices
    async def async_control_device(
        self, device_id: str, action: str, child_id: str | None = None
    ) -> bool:
        """Delegate device control to DeviceManager."""
        return await self.device_manager.async_control_device(
            device_id, action, child_id
        )

    async def async_ring_device(
        self, device_id: str, child_id: str | None = None
    ) -> bool:
        """Delegate device ring to DeviceManager."""
        return await self.device_manager.async_ring_device(device_id, child_id)

    async def async_block_app(
        self, app_name: str | list[str], account_id: str | None = None
    ) -> bool:
        return await self.app_manager.async_block_app(app_name, account_id)

    async def async_unblock_app(
        self, app_names: str | list[str], child_id: str | list | None = None
    ) -> bool:
        return await self.app_manager.async_unblock_app(app_names, child_id)

    async def async_set_app_daily_limit(
        self, package_name: str, minutes: int, account_id: str | None = None
    ) -> bool:
        return await self.app_manager.async_set_app_daily_limit(
            package_name, minutes, account_id
        )

    ##############################################
