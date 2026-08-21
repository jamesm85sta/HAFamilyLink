"""API client for Google Family Link integration."""

from __future__ import annotations

import logging

from custom_components.familylink.client.app_data import AppUsageData
from custom_components.familylink.client.app_manager import (
    AppUsageManager,
)
from custom_components.familylink.client.device_manager import DeviceManager
from custom_components.familylink.client.exceptions import NoSupervisedChildrenError
from custom_components.familylink.client.family_manager import FamilyManager
from custom_components.familylink.client.models import (
    Device,
    FamilyStatus,
    HTTPClientProtocol,
    Location,
)
from custom_components.familylink.client.notifications import NotificationManager
from custom_components.familylink.client.restrictions import (
    BedtimeManager,
    DailyLimitManager,
    SchoolTimeManager,
)

from .time_data_parser import TimeDataParser

_LOGGER = logging.getLogger(__name__)


class FamilyLinkClient:
    """Facade class for interacting with Google Family Link API."""

    def __init__(
        self,
        http_client: HTTPClientProtocol,
        timezone: str = "UTC",
        locations_enabled: bool = False,
    ) -> None:
        """Initialize the Family Link client registry.

        Args:
            hass: The Home Assistant core instance (used by BaseManager for ID resolution).
            http_client: An authenticated instance of the FamilyLinkHTTPClient.
        """
        self.http_client = http_client
        self.locations_enabled = locations_enabled
        # 1. Initialize core parsers and base managers
        self.time_data = TimeDataParser(http_client=self.http_client)
        self.family = FamilyManager(api_client=self.http_client)
        self.timezone = timezone
        self.apps_data = AppUsageData(
            http_client=self.http_client, timezone=self.timezone
        )
        self.notifications = NotificationManager(
            http_client=self.http_client,
            timezone=self.timezone,
        )
        # 2. Expose subsystem managers directly as public properties
        # This completely removes the need for pass-through boilerplate functions.
        self.devices = DeviceManager(
            http_client=self.http_client,
            app_data=self.apps_data,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.apps = AppUsageManager(
            http_client=self.http_client,
            app_data=self.apps_data,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.bedtime = BedtimeManager(
            http_client=self.http_client,
            app_data=self.apps_data,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.school_time = SchoolTimeManager(
            http_client=self.http_client,
            app_data=self.apps_data,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.daily_limits = DailyLimitManager(
            http_client=self.http_client,
            app_data=self.apps_data,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

    async def async_get_family_state(self) -> FamilyStatus:
        family_stat = FamilyStatus()
        family_stat.family = await self.family.async_get_family_members()

        if not family_stat.family or not family_stat.family.children:
            raise NoSupervisedChildrenError(
                "No supervised child accounts were found attached to this Google Family account."
            )

        for child_id, child in family_stat.family.children.items():
            time_data = await self.time_data.get_schedule(child_id)

            child.bedtime_enabled = time_data.bedtime_enabled
            child.bedtime_schedule = await self.bedtime.async_get_bedtime_schedule(
                child_id
            )

            child.always_allow_downtime = time_data.always_allow_downtime

            child.school_time_enabled = time_data.school_time_enabled
            child.school_time_schedule = (
                await self.school_time.async_get_school_time_schedule(child_id)
            )
            child.always_allow_schooltime = time_data.always_allow_schooltime

            child.daily_limits_enabled = time_data.daily_limits_enabled
            child.daily_limits_schedule = (
                await self.daily_limits.async_get_daily_limits_schedule(child_id)
            )
            app_full_data = await self.apps_data.async_get_apps_and_usage(child.id)
            child.apps = app_full_data.apps
            if self.locations_enabled:
                location = await self.devices.async_get_location(child.id)
                child.location = Location(
                    location.latitude,
                    location.longitude,
                    location.place_name,
                    location.source_device_id,
                    timestamp=location.timestamp_iso,
                )
            child.screen_time_reports[
                "today"
            ] = await self.apps_data.async_get_daily_screen_time(child.id)
            child.screen_time_reports[
                "7_day"
            ] = await self.apps_data.async_get_rolling_7_days_screen_time(child.id)
            child.screen_time_reports[
                "30_day"
            ] = await self.apps_data.async_get_all_data_screen_time(child.id)

            device_app_data = await self.apps_data.async_get_apps_and_usage(child_id)
            device_data = device_app_data.device_info
            applied_times = await self.time_data.get_applied_limits(child_id)
            for device_id, device_info in device_data.items():
                child.devices[device_id] = Device(
                    id=device_id,
                    name=device_info.name,
                    model=device_info.model,
                    capabilities=device_info.capabilities,
                    last_activity_time_millis=device_info.last_activity_time_millis,
                )
                if (
                    self.locations_enabled
                    and child.location.source_device_id == device_id
                ):
                    child.devices[device_id].battery_level = location.battery_level
                    child.devices[device_id].last_seen = location.timestamp_iso

                time_limits = applied_times.devices.get(device_id, {})
                if not time_limits:
                    continue
                child.devices[device_id].is_locked = time_limits.is_locked
                child.devices[device_id].is_bonus_active = time_limits.is_bonus_active
                child.devices[device_id].bonus_seconds = time_limits.bonus_seconds
                child.devices[device_id].used_msec = time_limits.used_msec
                child.devices[device_id].screen_time_reports[
                    "today"
                ] = await self.apps_data.async_get_daily_screen_time(
                    child.id, device_id
                )
                child.devices[device_id].screen_time_reports[
                    "7_day"
                ] = await self.apps_data.async_get_rolling_7_days_screen_time(
                    child.id, device_id
                )
                child.devices[device_id].screen_time_reports[
                    "30_day"
                ] = await self.apps_data.async_get_all_data_screen_time(
                    child.id, device_id
                )
                child.devices[
                    device_id
                ].bedtime = await self.bedtime.async_get_applied_bedtime_for_today(
                    child.id, device_id
                )
                child.devices[
                    device_id
                ].schooltime = (
                    await self.school_time.async_get_applied_school_time_for_today(
                        child.id, device_id
                    )
                )
                child.devices[
                    device_id
                ].daily_limit_today = (
                    await self.daily_limits.async_get_applied_daily_limit_for_today(
                        child_id, device_id
                    )
                )
                child.devices[
                    device_id
                ].active_bonus = await self.daily_limits.async_get_active_bonus(
                    child.id, device_id
                )
                time_limits = applied_times.devices.get(device_id, {})

        family_stat.notifications = await self.notifications.async_get_notifications()

        # --- DEBUG DUMP START ---

        import json

        from dataclasses import asdict
        from datetime import date, datetime, time
        from enum import Enum

        def sanitize_for_json(obj):
            """Recursively converts dates and enums to strings for JSON serialization (including dict keys)."""
            if isinstance(obj, dict):
                # Convert the key to a string if it's a date or enum, and recursively sanitize the value
                return {
                    str(k)
                    if isinstance(k, (date, datetime, Enum))
                    else k: sanitize_for_json(v)
                    for k, v in obj.items()
                }
            elif isinstance(obj, list):
                return [sanitize_for_json(v) for v in obj]
            elif isinstance(obj, (date, datetime)):
                return obj.isoformat()
            elif isinstance(obj, Enum):
                return obj.value
            elif isinstance(obj, time):
                return str(obj)
            return obj

        try:
            dump_path = "family_status_dump.json"
            # 1. Convert dataclasses to dict 2. Sanitize keys/values 3. Dump to file
            clean_dict = sanitize_for_json(asdict(family_stat))
            with open(dump_path, "w", encoding="utf-8") as f:
                json.dump(clean_dict, f, indent=2)
            # _LOGGER.debug("Successfully dumped FamilyStatus to %s", dump_path)
        except Exception as e:
            _LOGGER.error("Failed to dump FamilyStatus: %s", e)
        try:
            dump_path = "time_data_dump.json"
            # 1. Convert dataclasses to dict 2. Sanitize keys/values 3. Dump to file
            clean_dict = sanitize_for_json(asdict(time_data))
            with open(dump_path, "w", encoding="utf-8") as f:
                json.dump(clean_dict, f, indent=2)
            # _LOGGER.debug("Successfully dumped time_data to %s", dump_path)
        except Exception as e:
            _LOGGER.error("Failed to dump time_data: %s", e)
        try:
            dump_path = "applied_times_dump.json"
            # 1. Convert dataclasses to dict 2. Sanitize keys/values 3. Dump to file
            clean_dict = sanitize_for_json(asdict(applied_times))
            with open(dump_path, "w", encoding="utf-8") as f:
                json.dump(clean_dict, f, indent=2)
            # _LOGGER.debug("Successfully dumped applied_times to %s", dump_path)
        except Exception as e:
            _LOGGER.error("Failed to dump applied_times: %s", e)
        # --- DEBUG DUMP END ---

        return family_stat
