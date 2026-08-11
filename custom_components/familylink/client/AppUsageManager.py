from __future__ import annotations
from homeassistant.util import dt as dt_util
import json
import logging
from datetime import datetime, date, timedelta
from typing import Any

from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.exceptions import NetworkError

from custom_components.familylink.client.models import ScreenTimeReport, DailyUsage

from custom_components.familylink.client import (
    base_manager,
    family_link_http_client,
    family_manager,
)
from homeassistant.core import HomeAssistant

from .utils import people_url, get_short_app_name

_LOGGER = logging.getLogger(LOGGER_NAME)
import time


class AppUsageManager(base_manager.BaseManager):
    _APP_DATA_CACHE_TTL = 600  # ten mins

    def __init__(
        self,
        hass: HomeAssistant,
        http_client: family_link_http_client.FamilyLinkHTTPClient,
        family_manager: family_manager.FamilyManager,
    ) -> None:
        """Initialize device manager."""
        super().__init__(hass, http_client, family_manager)

        self._app_data_cache = APICache(
            http_client=self.http_client,
            # Google expects multiple capabilities as separate URL parameters
            # ?capabilities=CAPABILITY_APP_USAGE_SESSION&capabilities=CAPABILITY_SUPERVISION_CAPABILITIES
            params=[
                ("capabilities", "CAPABILITY_APP_USAGE_SESSION"),
                ("capabilities", "CAPABILITY_SUPERVISION_CAPABILITIES"),
            ],
            default_ttl=self._APP_DATA_CACHE_TTL,
            content_type="application/json",
        )
        self.family_manager = family_manager

    def clear_cache(self, child_id):
        url = people_url(child_id, "appsandusage")
        return self._app_data_cache.clear(url)

    async def async_get_apps_and_usage(
        self, child_id: str | None = None
    ) -> dict[str, Any]:
        """Get apps, devices, and usage data for a supervised account.

        Args:
                account_id: User ID of the supervised child (optional, uses cached ID if None)

        Returns:
                Complete apps and usage data including:
                - apps: List of installed apps with supervision settings
                - deviceInfo: List of devices
                - appUsageSessions: Daily screen time data per app
        """
        if child_id is None:
            _LOGGER.error("no account id provided in get app data")
        url = people_url(child_id, "appsandusage")
        data = await self._app_data_cache.get(url)

        _LOGGER.debug(
            "✓ Fetched usage data: %d apps, %d devices, %d usage sessions",
            len(data.get("apps", [])),
            len(data.get("deviceInfo", [])),
            len(data.get("appUsageSessions", [])),
        )
        return data

    async def async_get_this_week(
        self,
        device_id: str,
    ) -> dict[str, Any]:
        end_date = dt_util.now()
        start_date = end_date - timedelta(days=end_date.weekday())
        return await self.async_get_screen_time(device_id, start_date, end_date)

    async def async_get_rolling_7_days(
        self,
        device_id: str,
    ) -> dict[str, Any]:
        end_date = dt_util.now()
        start_date = end_date - timedelta(days=7)
        return await self.async_get_screen_time(device_id, start_date, end_date)

    async def async_get_month(
        self,
        device_id: str,
    ) -> dict[str, Any]:
        end_date = dt_util.now()
        start_date = dt_util.now().replace(day=1)
        return await self.async_get_screen_time(device_id, start_date, end_date)

    async def async_get_all_data(
        self,
        device_id: str,
    ) -> dict[str, Any]:
        end_date = dt_util.now()
        start_date = dt_util.now() - timedelta(days=29)
        return await self.async_get_screen_time(device_id, start_date, end_date)

    async def async_get_daily_screen_time(
        self,
        device_id: str,
        target_date: datetime | None = None,
    ) -> dict[str, Any]:
        if not target_date:
            target_date = dt_util.now()
        return await self.async_get_screen_time(device_id, target_date, target_date)

    async def async_get_screen_time(
        self,
        device_id: str,
        start_date: datetime,
        end_date: datetime,
    ) -> dict[str, Any] | None:
        """Get total screen time for a specific date range.

        Args:
                hass_d: Either a child or phone/laptop/tablet
        Returns:
                Dictionary with:
                - total_seconds: Total screen time in seconds
                - formatted: Formatted time string (HH:MM:SS)
                - hours: Hours component
                - minutes: Minutes component
                - seconds: Seconds component
                - app_breakdown: Per-app usage breakdown
        """

        child_id, g_device_id = self.extract_ids_from_device(
            self.hass, device_id, False
        )

        if start_date is None or end_date is None:
            _LOGGER.error("No start date and/or end date provided in get_screen_time")
            return None
        if device_id is None:
            _LOGGER.error("no account id provided in get_screen_time")
            return None

        start_boundary = start_date.date()
        end_boundary = end_date.date()

        data = await self.async_get_apps_and_usage(child_id)
        app_map = await self.async_get_app_map(child_id, package_to_name=True)
        total_seconds = 0
        app_breakdown = {}

        all_sessions = data.get("appUsageSessions", [])
        _LOGGER.debug("Found %d total app usage sessions", len(all_sessions))
        if all_sessions:
            _LOGGER.debug("First session example: %s", all_sessions[0])

        daily_data = {}
        for session in all_sessions:
            if g_device_id and session.get("deviceMudId") != g_device_id:
                continue
            session_date_data = session.get("date", {})
            try:
                session_date = date(
                    year=session_date_data.get("year"),
                    month=session_date_data.get("month"),
                    day=session_date_data.get("day"),
                )
            except (ValueError, TypeError):
                # Safely skip this session if Google returns incomplete date data
                _LOGGER.debug(
                    "Skipping session due to invalid date data: %s", session_date_data
                )
                continue
            # Check if this session is for the target date
            if start_boundary <= session_date <= end_boundary:
                # Extract seconds from "1809.5s" format
                usage_str = session.get("usage", "0s")
                try:
                    usage_seconds = float(usage_str.rstrip("s"))
                except (ValueError, TypeError):
                    _LOGGER.debug("Invalid usage format: %s", usage_str)
                    usage_seconds = 0
                total_seconds += usage_seconds

                # Track per-app usage
                pakage_name = session.get("appId", {}).get(
                    "androidAppPackageName", "unknown"
                )
                app_name = app_map.get(pakage_name, pakage_name)

                app_breakdown[app_name] = (
                    app_breakdown.get(app_name, 0.0) + usage_seconds
                )
                if session_date not in daily_data:
                    daily_data[session_date] = DailyUsage(0.0, {})

                day_data = daily_data[session_date]
                daily_data[session_date].total_seconds += usage_seconds
                daily_data[session_date].app_breakdown[app_name] = (
                    day_data.app_breakdown.get(app_name, 0.0) + usage_seconds
                )

        if not app_breakdown:
            _LOGGER.debug(
                "No app usage data found for %s-%s", start_date.date(), end_date.date()
            )

        return ScreenTimeReport(
            start_date=start_boundary,
            end_date=end_boundary,
            total_seconds=total_seconds,
            app_breakdown=app_breakdown,
            daily_data=daily_data,
        )

    async def async_get_app_map(self, child_id: str, package_to_name: bool = True):
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = apps_data.get("apps", [])
        if package_to_name:
            return {
                app.get("packageName"): app.get("title")
                for app in all_apps
                if app.get("title")
            }
        return {
            app.get("title"): app.get("packageName")
            for app in all_apps
            if app.get("title")
        }

    async def async_list_all_apps(
        self, child_id: str, nice_names: bool = True, short_name: bool = False
    ):
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = apps_data.get("apps", [])
        if nice_names:
            nice_list = [app.get("title") for app in all_apps if app.get("title")]

            if short_name:
                short_list = [get_short_app_name(title) for title in nice_list]
                return short_list
            return nice_list

        return [app.get("packageName") for app in all_apps if app.get("packageName")]

    async def _async_resolve_app_names(self, child_id: str, apps: str | list):
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = apps_data.get("apps", [])
        return_as_string = isinstance(apps, str)
        if return_as_string:
            apps = [apps]

        resolved_list = []
        for mystery_app in apps:
            if not mystery_app:
                continue
            # If it's already a raw package name (e.g. com.whatsapp), keep it
            if "." in mystery_app and " " not in mystery_app:
                resolved_list.append(mystery_app)
                continue
            mystery_app_sanitised = mystery_app.strip().lower()
            match_found = False
            for installed_app in all_apps:
                title = installed_app.get("title", "")
                if title.lower() == mystery_app_sanitised:
                    pkg = installed_app.get("packageName")
                    if pkg:
                        resolved_list.append(pkg)
                        match_found = True
                        break
            if not match_found:
                _LOGGER.warning("Package name not found for %s", mystery_app)
        if return_as_string:
            try:
                return resolved_list[0]
            except IndexError:
                return ""
        return resolved_list

    async def _async_resolve_package_names(self, child_id: str, apps: str | list):
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = apps_data.get("apps", [])
        return_as_string = isinstance(apps, str)
        if return_as_string:
            apps = [apps]

        resolved_list = []
        for mystery_app in apps:
            if not mystery_app:
                continue
            mystery_app_sanitised = mystery_app.strip().lower()
            match_found = False
            for installed_app in all_apps:
                pkg = installed_app.get("packageName", "")
                if pkg.lower() == mystery_app_sanitised:
                    title = installed_app.get("title")
                    if title:
                        resolved_list.append(title)
                        match_found = True
                        break
            if not match_found:
                _LOGGER.warning("App name not found for %s", mystery_app)
        if return_as_string:
            try:
                return resolved_list[0]
            except IndexError:
                return ""
        return resolved_list

    async def async_block_app(
        self, package_names: str | list[str], account_id: str | None = None
    ) -> bool:
        """Block a specific app.

        Args:
                package_name: Android package name (e.g., com.youtube.android)
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        if isinstance(package_names, str):
            package_names = [package_names]
        if not package_names:
            return True
        restrictions = [[[pkg], [1]] for pkg in package_names]
        # Format: [account_id, [[[package_name], [1]]]]
        # [1] = block flag
        payload = json.dumps([account_id, restrictions])
        url = people_url(account_id, "apps:updateRestrictions")
        try:
            await self.http_client.async_request("POST", url, data=payload)
            _LOGGER.info("Successfully blocked app: %s", package_names)
            return True
        except NetworkError:
            return False

    async def async_unblock_app(
        self, app_names: str | list[str], child_id: str | list | None = None
    ) -> bool:
        """Unblock a specific app by removing all restrictions.
        Args:
                app_names: Nice application names
                child_id: User ID of the supervised child (optional applies to all if absent)

        Returns:
                True if successful, False otherwise
        """
        if not child_id:
            children = await self.family_manager.async_get_all_supervised_children()
            account_ids = [child["id"] for child in children if child["id"]]
        elif isinstance(child_id, str):
            account_ids = [child_id]
        else:
            account_ids = child_id

        if isinstance(app_names, str):
            app_names = [app_names]

        if not app_names:
            return True
        Success = True
        for ident in account_ids:
            resolved_pkg_names = await self._async_resolve_app_names(ident, app_names)
            if not resolved_pkg_names:
                continue
            # Format: [account_id, [[[package_name], []]]]
            # Empty array = remove restrictions
            restrictions = [[[pkg], []] for pkg in resolved_pkg_names]
            payload = json.dumps([ident, restrictions])
            url = people_url(ident, "apps:updateRestrictions")
            try:
                await self.http_client.async_request("POST", url, data=payload)
                _LOGGER.info(
                    "Successfully unblocked apps %s for child %s",
                    resolved_pkg_names,
                    ident,
                )
            except NetworkError:
                _LOGGER.warning(
                    "HTTP call failed: for child: %s, packages: %s ",
                    ident,
                    resolved_pkg_names,
                )
                Success = False
        return Success

    async def async_set_app_daily_limit(
        self, package_name: str, minutes: int, account_id: str | None = None
    ) -> bool:
        """Set a daily time limit for a specific app.

        Args:
                package_name: Android package name (e.g., com.zhiliaoapp.musically)
                minutes: Daily limit in minutes (e.g., 60 for 1 hour). Use -1 to remove the limit entirely.
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "apps:updateRestrictions")
        if minutes == -2:
            # Unlimited time: [account_id, [[[package_name], null, null, [1]]]]
            # App ignores device daily limits entirely
            payload = json.dumps([account_id, [[[package_name], None, None, [1]]]])
            _LOGGER.debug("Setting app to unlimited time: %s", package_name)
        elif minutes >= 0:
            # Set limit: [account_id, [[[package_name], null, [minutes, 1]]]]
            # Note: minutes=0 means 0 minutes allowed (app completely blocked for today)
            payload = json.dumps([account_id, [[[package_name], None, [minutes, 1]]]])
            _LOGGER.debug(
                "Setting app daily limit: %s = %s minutes",
                package_name,
                minutes,
            )
        else:
            # Remove limit entirely (minutes == -1): [account_id, [[[package_name]]]]
            # This disables the per-app limit (app follows device limits)
            payload = json.dumps([account_id, [[[package_name]]]])
            _LOGGER.debug("Removing app daily limit: %s", package_name)

        try:
            await self.http_client.async_request("POST", url, data=payload)
            if minutes == -2:
                _LOGGER.info("Successfully set app to unlimited time: %s", package_name)
            elif minutes >= 0:
                _LOGGER.info(
                    "Successfully set app daily limit: %s = %s minutes",
                    package_name,
                    minutes,
                )
            else:
                _LOGGER.info("Successfully removed app daily limit: %s", package_name)
            return True
        except NetworkError:
            return False
