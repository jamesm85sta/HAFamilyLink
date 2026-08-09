"""API client for Google Family Link integration."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.familylink.const import (
    LOGGER_NAME,
)

from .AppUsageManager import AppUsageManager
from .DeviceManager import DeviceManager
from .FamilyLinkHTTPClient import FamilyLinkHTTPClient
from .FamilyManager import FamilyManager
from .restrictions import (
    BedtimeManager,
    DailyLimitManager,
    FocusModeManager,
    SchoolTimeManager,
    SlotResolver,
)

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyLinkClient:
    """Facade class for interacting with Google Family Link API."""

    # How long a fetched weekly schedule stays usable for slot-id lookups.
    # Writing a full week issues one call per day, so this collapses seven
    # fetches into one while staying short enough that an out-of-band schedule
    # change is picked up on the next write.
    _WEEKLY_SLOT_CACHE_TTL = 60  # seconds

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        """Initialize the Family Link client."""

        self.hass = hass
        self.config = config
        # account_id -> (fetched_at, raw timeLimit response) for weekly slot ids
        self._weekly_slot_cache: dict[str, tuple[float, Any]] = {}

        self.HTTPclient = FamilyLinkHTTPClient(hass, config)
        self.family_manager = FamilyManager(self.HTTPclient)
        self.device_manager = DeviceManager(self.HTTPclient, self.family_manager)
        self.app_manager = AppUsageManager(self.HTTPclient, self.family_manager)

        self.slot_manager = SlotResolver(self.HTTPclient, self.family_manager)
        self.bedtime_manager = BedtimeManager(
            hass, config, self.HTTPclient, self.family_manager
        )
        self.school_time_manager = SchoolTimeManager(
            hass, config, self.HTTPclient, self.family_manager
        )
        self.daily_limit_manager = DailyLimitManager(
            hass, config, self.HTTPclient, self.family_manager, self.slot_manager
        )
        self.focus_time_manager = FocusModeManager(
            hass, config, self.HTTPclient, self.family_manager, self.app_manager
        )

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

    async def async_get_location(
        self, account_id: str | None = None, refresh: bool = False
    ) -> dict[str, Any] | None:
        return await self.device_manager.async_get_location(account_id, refresh)

    # pass through functions - Family
    async def async_get_family_members(self) -> dict[str, Any]:
        return await self.family_manager.async_get_family_members()

    async def async_get_supervised_child_id(self) -> str:
        return await self.family_manager.async_get_supervised_child_id()

    async def async_get_all_supervised_children(self) -> list[dict[str, str]]:
        return await self.family_manager.async_get_all_supervised_children()

    # pass though functions - Apps & Usage:
    async def async_get_apps_and_usage(
        self, account_id: str | None = None
    ) -> dict[str, Any]:
        return await self.app_manager.async_get_apps_and_usage(account_id)

    async def async_get_daily_screen_time(
        self,
        account_id: str | None = None,
        target_date: datetime | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self.app_manager.async_get_daily_screen_time(
            account_id, target_date, data
        )

    async def async_list_all_apps(self, child_id: str, nice_names: bool = True):
        return await self.app_manager.async_list_all_apps(child_id, nice_names)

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
