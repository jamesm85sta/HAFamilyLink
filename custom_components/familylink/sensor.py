"""Sensor platform for Google Family Link integration."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    LOGGER_NAME,
)
from .coordinator import FamilyLinkDataUpdateCoordinator
from .entity import FamilyLinkAccountEntity, FamilyLinkDeviceEntity

_LOGGER = logging.getLogger(LOGGER_NAME)


from .client.capabilities import (
    CAPABILITY_APP_ACTIVITY,
    CAPABILITY_APP_USAGE_LIMIT,
    CAPABILITY_BATTERY_REPORTING,
    CAPABILITY_BEDTIME,
    CAPABILITY_SCHOOL_TIME_MODE,
    CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
    CAPABILITY_UNLOCK_FOR,
)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []

    for child in coordinator.data.family.children.values():
        entities.append(FamilyLinkChildInfoSensor(coordinator, child))
        entities.append(FamilyLinkAppSensor(coordinator, child))
        entities.append(NotificationSensor(coordinator, child))
        for period in ["today", "7_day", "30_day"]:
            entities.append(FamilyLinkScreenTimeSensor(coordinator, child, period))

        for device in child.devices.values():
            device_caps = device.capabilities or []
            if (
                CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE in device_caps
                or CAPABILITY_UNLOCK_FOR in device_caps
            ):
                entities.append(FamilyLinkBonusTimeSensor(coordinator, child, device))
            entities.append(NextRestrictionSensor(coordinator, child, device))

            if CAPABILITY_APP_USAGE_LIMIT in device_caps:
                entities.append(ScreenTimeRemainingSensor(coordinator, child, device))
            if CAPABILITY_BATTERY_REPORTING in device_caps:
                entities.append(
                    FamilyLinkBatteryLevelSensor(coordinator, child, device)
                )
            if CAPABILITY_APP_ACTIVITY in device_caps:
                for period in ["today", "7_day", "30_day"]:
                    entities.append(
                        FamilyLinkDeviceScreenTimeSensor(
                            coordinator, child, device, period
                        )
                    )

    async_add_entities(entities, update_before_add=True)


class FamilyLinkBonusTimeSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor displaying the expiration time of an active bonus."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:timer-star"
    _attr_translation_key = "active_bonus_time"

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{self._device_id}_active_bonus_end"

    @property
    def native_value(self) -> datetime.datetime | None:
        """Return the exact datetime when the bonus expires."""
        for child in self.coordinator.data.family.children.values():
            if self._device_id in child.devices:
                device = child.devices[self._device_id]
                bonus = getattr(device, "active_bonus", None)

                if bonus and bonus.is_active:
                    # Calculate expiration: Start Epoch + Duration
                    start_epoch_sec = bonus.timestamp_ms / 1000.0
                    expiration_epoch = start_epoch_sec + bonus.bonus_seconds

                    # Return a timezone-aware UTC datetime for HA
                    return dt_util.utc_from_timestamp(expiration_epoch)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the original grant amount for automations."""
        attributes = dict(super().extra_state_attributes or {})
        for child in self.coordinator.data.family.children.values():
            if self._device_id in child.devices:
                device = child.devices[self._device_id]
                bonus = getattr(device, "active_bonus", None)

                if bonus and bonus.is_active:
                    attributes["granted_minutes"] = int(bonus.bonus_seconds // 60)
                    attributes["started_at"] = dt_util.utc_from_timestamp(
                        bonus.timestamp_ms / 1000.0
                    ).isoformat()
                    attributes["remaining_mins"] = bonus.remaining_time
        return attributes


class NotificationSensor(FamilyLinkAccountEntity, SensorEntity):
    _attr_translation_key = "notification_sensor"
    _attr_icon = "mdi:bell-ring"

    def __init__(
        self,
        coordinator,
        child,
    ) -> None:
        super().__init__(coordinator, child.id, child.first_name)
        self._attr_unique_id = f"{DOMAIN}_{child.id}_notifications"

    @property
    def native_value(self) -> int:
        """Return the number of active, un-dismissed notifications."""
        return len(self._get_active_notifications())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the full notification payloads for automations to parse."""
        return {"active_requests": self._get_active_notifications()}

    def _get_active_notifications(self) -> list[dict[str, Any]]:
        """Helper to fetch notifications and filter out locally dismissed ones."""

        all_notes = self.coordinator.data.notifications
        active_notifs = []
        # Fallback to empty set if dismissed_ids hasn't been initialized yet
        dismissed = getattr(self.coordinator, "dismissed_ids", set())

        for notif in all_notes:
            if notif.child_id == self._child_id:
                notif_id = getattr(notif, "notification_id", None)
                if notif_id and notif_id not in dismissed:
                    # Serialize the notification object to a dictionary for HA attributes
                    active_notifs.append(
                        {
                            "id": notif_id,
                            "type": getattr(notif, "notification_type", "unknown"),
                            "is_pending_approval": getattr(
                                notif, "is_pending_approval", "unknown"
                            ),
                            "icon_url": getattr(notif, "icon_url", None),
                            "title": getattr(notif, "title", "New Request"),
                            "subtitle": getattr(notif, "subtitle", "New Request"),
                            "transaction_id": getattr(notif, "transaction_id", ""),
                            "approval_details": getattr(notif, "approval_details", ""),
                            "timestamp": getattr(notif, "timestamp", None),
                        }
                    )

        return active_notifs


class ScreenTimeRemainingSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing remaining screen time for a device."""

    _attr_translation_key = "time_remaining_sensor"

    def __init__(
        self,
        coordinator,
        child,
        device,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        # Removed the colon for cleaner UI sorting!
        self._attr_unique_id = (
            f"{DOMAIN}_{child.id}_{self._device_id}_screen_time_remaining"
        )
        self._attr_icon = "mdi:clock-time-four-outline"
        self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        self._attr_device_class = SensorDeviceClass.DURATION
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def available(self) -> bool:
        """Sensor is only available if Daily Limits are active today."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not child.daily_limits_enabled:
            return False

        if getattr(device, "daily_limit_today", None):
            return device.daily_limit_today.enabled

        if child.daily_limits_schedule:
            today_idx = dt_util.now().isoweekday()
            for entry in child.daily_limits_schedule:
                if entry.day == today_idx:
                    return entry.enabled

        return False

    @property
    def native_value(self) -> int | None:
        """Calculate Remaining Minutes = Allowed - Used."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device or not self.available:
            return None

        # Use your existing helper to safely get today's target minutes
        allowed_minutes = self.get_today_daily_limit()

        # Convert used milliseconds to minutes safely
        used_minutes = getattr(device, "used_msec", 0) // 60000

        # Calculate remaining time, preventing negative numbers if they went over
        remaining = allowed_minutes - used_minutes
        return max(0, remaining)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes safely."""
        attributes = dict(super().extra_state_attributes or {})

        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device:
            return attributes

        allowed_minutes = self.get_today_daily_limit()
        used_minutes = getattr(device, "used_msec", 0) // 60000

        attributes["total_allowed_minutes"] = allowed_minutes
        attributes["used_minutes"] = used_minutes
        attributes["daily_limit_enabled"] = child.daily_limits_enabled

        # Calculate percentage used safely
        if allowed_minutes > 0:
            percent_used = (used_minutes / allowed_minutes) * 100
            # Cap at 100% just in case usage exceeds the limit
            attributes["percentage_used"] = min(round(percent_used, 1), 100.0)
        else:
            attributes["percentage_used"] = 0.0

        return attributes


class NextRestrictionSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor showing the absolute timestamp of the next upcoming restriction."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-alert-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, child, device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)
        self._attr_translation_key = "next_restriction"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{self._device_id}_next_restriction"

    def _get_next_event(self) -> tuple[str, datetime.datetime] | None:
        """Helper to safely calculate and return the next event tuple."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        if not child or not device:
            return None

        now = dt_util.now()
        upcoming_events = []

        if child.bedtime_enabled and CAPABILITY_BEDTIME in device.capabilities:
            # Look ahead up to 7 days to find the next active bedtime
            for day_offset in range(-1, 8):
                check_date = now + timedelta(days=day_offset)
                check_day_idx = check_date.isoweekday()

                # Use the STRICT method that returns None for disabled days
                times = self.get_bedtime_for_day(check_day_idx)

                if times and len(times) == 2:
                    bedtime_start, bedtime_end = times

                    start_dt = datetime.combine(
                        check_date.date(), bedtime_start, now.tzinfo
                    )
                    end_dt = datetime.combine(
                        check_date.date(), bedtime_end, now.tzinfo
                    )

                    # Handle overnight wraparound for this specific day
                    if end_dt <= start_dt:
                        end_dt += timedelta(days=1)

                    # Only add events if they haven't happened yet
                    if start_dt > now:
                        upcoming_events.append(("Bedtime Starts", start_dt))
                    if end_dt > now:
                        upcoming_events.append(("Bedtime Ends", end_dt))

                    # Once we find the next valid block, stop looking ahead for bedtime
                    if upcoming_events:
                        break

        if (
            child.school_time_enabled
            and CAPABILITY_SCHOOL_TIME_MODE in device.capabilities
        ):
            for day_offset in range(8):
                check_date = now + timedelta(days=day_offset)
                check_day_idx = check_date.isoweekday()
                school_times = self.get_schooltime_for_day(check_day_idx)
                if school_times and len(school_times) >= 2:
                    start_dt = datetime.combine(
                        check_date.date(), school_times[0], now.tzinfo
                    )
                    end_dt = datetime.combine(
                        check_date.date(), school_times[-1], now.tzinfo
                    )
                    if start_dt > now:
                        upcoming_events.append(("School Time Starts", start_dt))
                    if end_dt > now:
                        upcoming_events.append(("School Time Ends", end_dt))

        if not upcoming_events:
            return None

        upcoming_events.sort(key=lambda x: x[1])
        return upcoming_events[0]

    @property
    def native_value(self) -> datetime.datetime | None:
        """Return the timezone-aware datetime of the next restriction."""
        event = self._get_next_event()
        return event[1] if event else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Safely calculate formatting string for attributes without mutating state."""
        attributes = dict(super().extra_state_attributes or {})
        event = self._get_next_event()

        if event:
            event_name, event_dt = event
            diff_seconds = int((event_dt - dt_util.now()).total_seconds())

            if diff_seconds <= 0:
                time_string = "Active now"
            else:
                hours = diff_seconds // 3600
                minutes = (diff_seconds % 3600) // 60
                if hours > 0:
                    time_string = f"in {hours}h {minutes}m"
                else:
                    time_string = f"in {minutes}m"

            attributes["restriction_type"] = event_name
            attributes["time_string"] = time_string
            attributes["next_restriction_str"] = f"{event_name} {time_string}"

        else:
            attributes["restriction_type"] = "None"
            attributes["time_string"] = None
            attributes["next_restriction_str"] = "No upcoming restrictions"

        return attributes


class FamilyLinkScreenTimeSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for Child's Screen Time over a specific period."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:cellphone-information"
    _attr_translation_key = "screen_time_sensor"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child,
        period: str,  # "today", "7_day", or "30_day"
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, child.id, child.first_name)
        self._period = period
        self._attr_translation_key = f"screen_time_{period}"

        # Format the name based on the period (e.g., "Ben Screen Time (7 Days)")
        period_label = period.replace("_", " ").title()
        if period == "7_day":
            period_label = "7 Days"
        elif period == "30_day":
            period_label = "30 Days"

        self._attr_unique_id = f"{DOMAIN}_{child.id}_screen_time_{period}"

    @property
    def native_value(self) -> int | None:
        """Return the total screen time in minutes."""
        child = self.coordinator.data.family.children.get(self._child_id)
        if not child or not child.screen_time_reports:
            return None

        report = child.screen_time_reports.get(self._period)
        if not report:
            return 0

        # Convert total_seconds to minutes
        return int(report.total_seconds // 60)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the Top Apps breakdown in attributes."""
        attributes = dict(super().extra_state_attributes or {})
        child = self.coordinator.data.family.children.get(self._child_id)

        if not child or not child.screen_time_reports:
            return attributes

        report = child.screen_time_reports.get(self._period)
        if not report or not report.app_breakdown:
            return attributes

        # 1. Get the app breakdown dictionary {"App Name": seconds}
        app_breakdown = report.app_breakdown

        # 2. Sort it by highest usage first
        sorted_apps = sorted(
            app_breakdown.items(), key=lambda item: item[1], reverse=True
        )

        # 3. Take the Top 10 and format them nicely into minutes
        top_apps = {}
        for app_name, seconds in sorted_apps[:10]:
            if seconds >= 60:  # Only bother showing apps used for at least 1 minute
                top_apps[app_name] = f"{int(seconds // 60)} min"

        attributes["top_apps"] = top_apps
        attributes["start_date"] = report.start_date
        attributes["end_date"] = report.end_date

        if getattr(report, "daily_data", None):
            daily_history = []
            for d_date, d_usage in report.daily_data.items():
                daily_history.append(
                    {
                        "date": d_date.isoformat(),
                        "minutes": int(d_usage.total_seconds // 60),
                    }
                )
            # Sort chronologically just to be safe
            daily_history.sort(key=lambda x: x["date"])
            attributes["daily_history"] = daily_history

        return attributes


class FamilyLinkAppSensor(FamilyLinkAccountEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "app_sensor"
    _attr_icon = "mdi:apps"

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child.id, child_name=child.first_name
        )
        self._attr_unique_id = f"{DOMAIN}_{child.id}_child_apps_info"

    @property
    def native_value(self):
        child = self.coordinator.data.family.children.get(self._child_id, None)
        if not child or not child.apps:
            return None
        return sum(
            1
            for app in child.apps
            if app.device_ids != [] and app.device_ids is not None
        )

    @property
    def available(self) -> bool:
        child = self.coordinator.data.family.children.get(self._child_id, None)
        if not child:
            return False
        return child.apps != [] and child is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        child = self.coordinator.data.family.children.get(self._child_id, None)

        attributes = dict(super().extra_state_attributes or {})

        if not child or not child.apps:
            return attributes
        attributes["number_apps"] = len(child.apps)
        attributes["blocked_apps"] = [
            app.short_name for app in child.apps if app.is_blocked
        ]
        attributes["number_blocked_apps"] = len(attributes["blocked_apps"])
        attributes["time_limited_apps"] = [
            app.short_name for app in child.apps if app.has_daily_limit
        ]
        attributes["number_time_limited_apps"] = len(attributes["time_limited_apps"])
        attributes["always_allow_apps"] = [
            app.short_name for app in child.apps if app.is_always_allowed
        ]
        attributes["number_always_allow_apps"] = len(attributes["always_allow_apps"])
        attributes["normal_apps"] = [
            app.short_name
            for app in child.apps
            if app.short_name
            not in (
                attributes["blocked_apps"]
                + attributes["time_limited_apps"]
                + attributes["always_allow_apps"]
            )
        ]
        attributes["number_normal_apps"] = len(attributes["normal_apps"])
        return attributes


class FamilyLinkDeviceScreenTimeSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor for a specific device's Screen Time over a specific period."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:cellphone-information"

    def __init__(
        self,
        coordinator,
        child,
        device,
        period: str,  # "today", "7_day", or "30_day"
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        self._period = period
        self._attr_translation_key = f"dev_screen_time_{period}"
        self._attr_unique_id = f"{DOMAIN}_{child.id}_{device.id}_screen_time_{period}"

    @property
    def native_value(self) -> int | None:
        """Return the total screen time in minutes for this specific device."""
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not device or getattr(device, "screen_time_reports", None) is None:
            return None

        report = device.screen_time_reports.get(self._period)
        if not report:
            return 0

        return int(report.total_seconds // 60)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the Top Apps breakdown for this specific device."""
        attributes = dict(super().extra_state_attributes or {})
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not device or getattr(device, "screen_time_reports", None) is None:
            return attributes

        report = device.screen_time_reports.get(self._period)
        if not report or not report.app_breakdown:
            return attributes

        app_breakdown = report.app_breakdown
        sorted_apps = sorted(
            app_breakdown.items(), key=lambda item: item[1], reverse=True
        )

        top_apps = {}
        for app_name, seconds in sorted_apps[:10]:
            if seconds >= 60:
                top_apps[app_name] = f"{int(seconds // 60)} min"

        attributes["top_apps"] = top_apps
        attributes["start_date"] = report.start_date
        attributes["end_date"] = report.end_date

        if getattr(report, "daily_data", None):
            daily_history = []
            for d_date, d_usage in report.daily_data.items():
                daily_history.append(
                    {
                        "date": d_date.isoformat(),
                        "minutes": int(d_usage.total_seconds // 60),
                    }
                )
            # Sort chronologically just to be safe
            daily_history.sort(key=lambda x: x["date"])
            attributes["daily_history"] = daily_history
        return attributes


class FamilyLinkChildInfoSensor(FamilyLinkAccountEntity, SensorEntity):
    """Sensor for supervised child information."""

    _attr_icon = "mdi:account-child"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "child_info"

    def __init__(self, coordinator: FamilyLinkDataUpdateCoordinator, child) -> None:
        """Initialize the sensor."""
        super().__init__(
            coordinator=coordinator, child_id=child.id, child_name=child.first_name
        )
        self._attr_unique_id = f"{DOMAIN}_{child.id}_child_info"

    @property
    def native_value(self) -> str | None:
        """Return the child's display name."""
        child = self.coordinator.data.family.children.get(self._child_id, None)
        if not child:
            return None
        return child.name

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return self.coordinator.data.family.children.get(self._child_id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        child = self.coordinator.data.family.children.get(self._child_id, None)

        attributes = dict(super().extra_state_attributes or {})

        if not child:
            return attributes

        attributes["user_id"] = child.id
        attributes["role"] = child.role
        attributes["name"] = child.name
        attributes["given_name"] = child.first_name
        attributes["family_name"] = child.family_name
        attributes["email"] = child.email
        attributes["birthday"] = child.birthday
        attributes["gender"] = child.gender
        return attributes

    @property
    def entity_picture(self) -> str | None:
        """Return the child's Google Profile Picture for the dashboard UI."""
        child = self.coordinator.data.family.children.get(self._child_id)
        if child and child.profile_image_url:
            return child.profile_image_url
        return None


# class ActiveBonusSensor(FamilyLinkDeviceEntity, SensorEntity):
#     """Sensor showing active time bonus for a device."""

#     def __init__(
#         self,
#         coordinator: FamilyLinkDataUpdateCoordinator,
#         device,
#         child_id: str,
#         child_name: str,
#     ) -> None:
#         """Initialize the sensor."""
#         super().__init__(coordinator, device, child_id, child_name)

#         self._attr_name = f"{self._device_name} Active Bonus"
#         self._attr_unique_id = f"{DOMAIN}_{child_id}_{self._device_id}_active_bonus"
#         self._attr_icon = "mdi:clock-plus-outline"
#         self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
#         self._attr_device_class = SensorDeviceClass.DURATION
#         self._attr_state_class = SensorStateClass.MEASUREMENT

#     @property
#     def native_value(self) -> int | None:
#         """Return active bonus time in minutes."""
#         time_data = self._get_device_time_data()
#         return time_data.get("bonus_minutes", 0) if time_data else None

#     @property
#     def extra_state_attributes(self) -> dict[str, Any]:
#         """Return extra state attributes."""
#         attributes = dict(super().extra_state_attributes or {})
#         time_data = self._get_device_time_data() or {}
#         bonus_mins = time_data.get("bonus_minutes", 0)
#         attributes["has_bonus"] = bonus_mins > 0
#         return attributes


class FamilyLinkBatteryLevelSensor(FamilyLinkDeviceEntity, SensorEntity):
    """Sensor for device battery level (from location data)."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_translation_key = "sensor_battery_level"

    def __init__(
        self,
        coordinator: FamilyLinkDataUpdateCoordinator,
        child,
        device,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, child.id, child.first_name)

        self._attr_unique_id = f"{DOMAIN}_{child.id}_{self._device_id}_battery_level"

    @property
    def native_value(self) -> int | None:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        return getattr(device, "battery_level", None)

    @property
    def available(self) -> bool:
        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None
        return device is not None and getattr(device, "battery_level", None) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes safely."""
        attributes = dict(super().extra_state_attributes or {})

        child = self.coordinator.data.family.children.get(self._child_id)
        device = child.devices.get(self._device_id) if child else None

        if not child or not device:
            return attributes
        attributes["last_seen"] = device.last_seen
        return attributes
