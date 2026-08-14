"""
Provides the AppUsageManager class for managing Google Family Link app limits,
blocking, and screen time reporting.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from collections.abc import Callable
from typing import Any
from custom_components.familylink.client.models import FamilyLinkTarget

from custom_components.familylink.client.models import HTTPClientProtocol
from custom_components.familylink.client import (
    base_manager,
    time_data_parser,
)
from custom_components.familylink.client import family_manager as fm
from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.const import (
    APP_DATA_CACHE_TTL,
    APP_LIMIT_REMOVE,
    APP_LIMIT_UNLIMITED,
    MAX_DAILY_MINUTES,
    SCREEN_TIME_QUERY_BUFFER_DAYS,
    TOGGLE_ALWAYS_ALLOW_DOWNTIME,
    TOGGLE_ALWAYS_ALLOW_SCHOOLTIME,
)
from custom_components.familylink.client.models import DailyUsage, ScreenTimeReport

from .utils import get_short_app_name, people_url

_LOGGER = logging.getLogger(__name__)


class AppUsageManager(base_manager.BaseManager):
    """
    Manager for handling app usage limits, app blocking,
    and retrieving screen time statistics for supervised accounts.
    """

    def __init__(
        self,
        http_client: HTTPClientProtocol,
        time_parser: time_data_parser.TimeDataParser,
        family_mng: fm.FamilyManager,
        timezone: str,
    ) -> None:
        """Initialize the AppUsageManager.

        Args:
            hass: The Home Assistant core instance.
            http_client: Low-level client for network requests.
            family_manager: HTTP client for family management endpoints.
        """
        super().__init__(
            http_client=http_client,
            time_parser=time_parser,
            family_mng=family_mng,
            timezone=timezone,
        )

        self._app_data_cache = APICache(
            http_client=self.http_client,
            params=[
                ("capabilities", "CAPABILITY_APP_USAGE_SESSION"),
                ("capabilities", "CAPABILITY_SUPERVISION_CAPABILITIES"),
            ],
            default_ttl=APP_DATA_CACHE_TTL,
            content_type="application/json",
        )

    def clear_cache(self, child_id):
        """Clear the cached app and usage data for a specific child.

        Args:
            child_id: User ID of the supervised child.
        """
        url = people_url(child_id, "appsandusage")
        return self._app_data_cache.clear(url)

    async def async_get_apps_and_usage(
        self, child_id: str | None = None
    ) -> dict[str, Any]:
        """Get apps, devices, and usage data for a supervised account.

        Args:
            child_id: User ID of the supervised child.

        Returns:
            Complete apps and usage data including:
            - apps: List of installed apps with supervision settings.
            - deviceInfo: List of devices.
            - appUsageSessions: Daily screen time data per app.
        """
        if child_id is None:
            _LOGGER.error("no account id provided in get app data")
            return {}
        url = people_url(child_id, "appsandusage")
        data = await self._app_data_cache.get(url)
        if not data:
            data = {}
        # _LOGGER.debug(
        #     "✓ Fetched usage data: %d apps, %d devices, %d usage sessions",
        #     len(data.get("apps", [])),
        #     len(data.get("deviceInfo", [])),
        #     len(data.get("appUsageSessions", [])),
        # )
        return data

    async def async_get_this_week_screen_time(
        self,
        child_id: str,
        device_id: str | None,
    ) -> ScreenTimeReport:
        """Retrieve screen time data for the current week starting from Monday.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = end_date - timedelta(days=end_date.weekday())
        return await self.async_get_screen_time(
            child_id, device_id, start_date, end_date
        )

    async def async_get_rolling_7_days_screen_time(
        self,
        child_id: str,
        device_id: str | None,
    ) -> ScreenTimeReport:
        """Retrieve screen time data for the previous 7 rolling days.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = end_date - timedelta(days=7)
        return await self.async_get_screen_time(
            child_id, device_id, start_date, end_date
        )

    async def async_get_month_screen_time(
        self,
        child_id: str,
        device_id: str | None,
    ) -> ScreenTimeReport:
        """Retrieve screen time data for the current month starting from the 1st.

        Args:
        child_id: the google id representing the child
        device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = datetime.now(ZoneInfo(self.timezone)).replace(day=1)
        return await self.async_get_screen_time(
            child_id, device_id, start_date, end_date
        )

    async def async_get_all_data_screen_time(
        self,
        child_id: str,
        device_id: str | None,
    ) -> ScreenTimeReport:
        """Retrieve screen time data for the maximum allowed 30-day historical window.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
        """
        start_date = datetime.now(ZoneInfo(self.timezone)).replace(day=1)

        end_date = datetime.now(ZoneInfo(self.timezone)) - timedelta(days=29)
        return await self.async_get_screen_time(
            child_id, device_id, start_date, end_date
        )

    async def async_get_daily_screen_time(
        self,
        child_id: str,
        device_id: str | None,
        target_date: datetime | None = None,
    ) -> ScreenTimeReport:
        """Retrieve screen time data for a single specific date.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
            target_date: The specific date to query. Defaults to today if None.
        """
        if not target_date:
            target_date = datetime.now(ZoneInfo(self.timezone))
        return await self.async_get_screen_time(
            child_id, device_id, target_date, target_date
        )

    async def async_get_screen_time(
        self,
        child_id: str,
        device_id: str,
        start_date: datetime,
        end_date: datetime,
    ) -> ScreenTimeReport | None:
        """Get total screen time and app usage breakdown for a specific date range.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
            start_date: The beginning of the date range to query.
            end_date: The end of the date range to query.

        Returns:
            A ScreenTimeReport containing:
            - start_date & end_date: The evaluated boundary dates.
            - total_seconds: Total screen time in seconds.
            - app_breakdown: Dictionary mapping app names to their usage in seconds.
            - daily_data: Dictionary mapping specific dates to their DailyUsage.
        """

        if child_id is None:
            raise ValueError("no device id provided in get_screen_time")

        if (
            start_date is None
            or end_date is None
            or not isinstance(start_date, datetime)
            or not isinstance(end_date, datetime)
        ):
            raise ValueError(
                "No start date and/or end date provided in get_screen_time"
            )

        now_local = datetime.now(ZoneInfo(self.timezone))
        if start_date > now_local or end_date > now_local:
            raise ValueError("Cannot query screen time data for future dates.")
        if start_date > end_date:
            raise ValueError("start_date cannot be later than end_date.")
        earliest_allowed_date = now_local - timedelta(
            days=SCREEN_TIME_QUERY_BUFFER_DAYS
        )
        if start_date < earliest_allowed_date:
            raise ValueError(
                "Screen time history is only available for the last 30 days."
            )

        start_boundary = start_date.date()
        end_boundary = end_date.date()

        data = await self.async_get_apps_and_usage(child_id)
        app_map = await self.async_get_app_map(child_id, package_to_name=True)
        total_seconds = 0
        app_breakdown = {}

        all_sessions = data.get("appUsageSessions", [])
        # _LOGGER.debug("Found %d total app usage sessions", len(all_sessions))

        daily_data = {}
        for session in all_sessions:
            if device_id and session.get("deviceMudId") != device_id:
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
                package_name = (session.get("appId") or {}).get(
                    "androidAppPackageName", "unknown"
                )
                app_name = str(app_map.get(package_name, package_name))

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
        """Generate a mapping dictionary between Android package names and readable app titles.

        Args:
            child_id: User ID of the supervised child.
            package_to_name: If True, returns {package_name: title}. If False,
            returns {title: package_name}.
        """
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
        self,
        child_id: str,
        nice_names: bool = True,
        short_name: bool = False,
        app_filter: str = "all",
    ):
        """Retrieve a list of installed apps for a child, optionally filtered by supervision state.

        Args:
            child_id: User ID of the supervised child.
            nice_names: If True, returns human-readable titles. If False, returns package names.
            short_name: If True, formats the titles into a shorter string using get_short_app_name.
            app_filter: Filter criteria ('all', 'blocked', 'always_allow', or 'time_limited').
        """
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = apps_data.get("apps", [])

        filtered_apps = []
        if app_filter == "all":
            filtered_apps = all_apps
        elif app_filter == "blocked":
            filtered_apps = [
                app
                for app in all_apps
                if (app.get("supervisionSetting") or {}).get("hidden")
            ]
        elif app_filter == "always_allow":
            for app in all_apps:
                supervision = app.get("supervisionSetting") or {}
                if not supervision.get("hidden"):
                    always_allow_info = supervision.get("alwaysAllowedAppInfo") or {}
                    if (
                        always_allow_info.get("alwaysAllowedState")
                        == "alwaysAllowedStateEnabled"
                    ):
                        filtered_apps.append(app)
        elif app_filter == "time_limited":
            for app in all_apps:
                supervision = app.get("supervisionSetting") or {}
                if not supervision.get("hidden"):
                    usage_limit = supervision.get("usageLimit") or {}
                    if usage_limit.get("enabled"):
                        filtered_apps.append(app)
        else:
            _LOGGER.warning(
                "Filter string not recognised in list all apps: %s", app_filter
            )
            filtered_apps = all_apps

        if nice_names:
            nice_list = [app.get("title") for app in filtered_apps if app.get("title")]

            if short_name:
                return [get_short_app_name(title) for title in nice_list]
            return nice_list

        return [
            app.get("packageName") for app in filtered_apps if app.get("packageName")
        ]

    async def _async_resolve_app_names(
        self, child_id: str, apps: str | list[str]
    ) -> str | list[str]:
        """Resolve app package names from human-readable titles safely with fallback handling.

        Args:
            child_id: User ID of the supervised child.
            apps: A single app title string or list of title strings.
        """
        app_map = await self.async_get_app_map(child_id, package_to_name=False)
        if not isinstance(app_map, dict):
            app_map = {}

        return_as_string = isinstance(apps, str)
        if return_as_string:
            if not apps.strip():
                return ""
            app_list = [apps]
        else:
            app_list = apps if isinstance(apps, list) else []

        resolved_list = [app_map.get(name, name) for name in app_list]
        if return_as_string:
            return resolved_list[0] if resolved_list else ""
        return resolved_list

    async def _async_resolve_package_names(self, child_id: str, apps: str | list):
        """Resolve human-readable titles from app package names safely with fallback handling.

        Args:
            child_id: User ID of the supervised child.
            apps: A single package name string or list of package name strings.
        """
        app_map = await self.async_get_app_map(child_id, package_to_name=True)
        if not isinstance(app_map, dict):
            app_map = {}

        return_as_string = isinstance(apps, str)
        if return_as_string:
            if not apps.strip():
                return ""
            app_list = [apps]
        else:
            app_list = apps if isinstance(apps, list) else []

        resolved_list = [app_map.get(pkg, pkg) for pkg in app_list]
        if return_as_string:
            return resolved_list[0] if resolved_list else ""
        return resolved_list

    async def async_block_app(
        self, targets: list[FamilyLinkTarget], app_names: str | list[str]
    ) -> bool:
        """Block one or more specific apps for the targeted devices/accounts.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
            app_names: A single human-readable app name or list of names to block.

        Returns:
            True if successful, False otherwise.
        """
        return await self._async_update_app_restrictions(
            targets,
            app_names,
            "Successfully blocked apps for: %s",
            lambda pkg: [[pkg], [1]],
        )

    async def async_unblock_app(
        self, targets: list[FamilyLinkTarget], app_names: str | list[str]
    ) -> bool:
        """Unblock one or more specific apps by removing all restrictions.

        Args:
            targets: list of FamilyLinkTargets to apply the action to

            app_names: A single human-readable app name or list of names to unblock.

        Returns:
            True if successful, False otherwise.
        """
        return await self._async_update_app_restrictions(
            targets,
            app_names,
            "Successfully unblocked apps for: %s",
            lambda pkg: [[pkg], []],
        )

    async def async_set_app_daily_limit(
        self, targets: list[FamilyLinkTarget], app_names: str | list[str], minutes: int
    ) -> bool:
        """Set a daily time limit for one or more specific apps.

        Args:
            device_ids: A single device/child ID, list of IDs, or 'all'.
            app_names: A single human-readable app name or list of names.
            minutes: Daily limit in minutes (e.g., 60 for 1 hour).
            Use LIMIT_UNLIMITED (-2) for always allows, or
            LIMIT_REMOVE (-1) to remove specific rules.

        Returns:
            True if successful, False otherwise.
        """
        if (
            minutes < 0
            and minutes not in (APP_LIMIT_UNLIMITED, APP_LIMIT_REMOVE)
            or minutes > MAX_DAILY_MINUTES
        ):
            raise ValueError(
                f"Invalid minutes value: {minutes}. Must be >= 0, APP_LIMIT_UNLIMITED (-2), or APP_LIMIT_REMOVE (-1) and less than 1440"
            )

        def _restriction_builder(pkg: str) -> list[Any]:
            if minutes == APP_LIMIT_UNLIMITED:
                return [[pkg], None, None, [1]]
            elif minutes >= 0:
                return [[pkg], None, [minutes, 1]]
            elif minutes == APP_LIMIT_REMOVE:
                return [[pkg]]
            return []

        return await self._async_update_app_restrictions(
            targets,
            app_names,
            "Successfully updated app limits for account: %s",
            _restriction_builder,
        )

    async def _async_update_app_restrictions(
        self,
        targets: list[FamilyLinkTarget],
        app_names: str | list[str],
        success_msg: str,
        restriction_builder: Callable[[str], list[Any]],
    ) -> bool:
        """Private helper to DRY out app restriction updates."""
        if isinstance(app_names, str):
            app_names = [app_names]
        if not app_names:
            return True
        if any(not name or not name.strip() for name in app_names):
            raise ValueError("App names cannot be empty or blank.")

        async def _action(account_id: str):
            resolved_pkg_names = await self._async_resolve_app_names(
                account_id, app_names
            )
            if not resolved_pkg_names:
                return

            restrictions = [restriction_builder(pkg) for pkg in resolved_pkg_names]
            if restrictions:
                payload = json.dumps([account_id, restrictions])
                url = people_url(account_id, "apps:updateRestrictions")
                await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_accounts(
            targets,
            success_msg,
            _action,
            self.clear_cache,
        )

    async def async_allow_always_apps_in_downtime(
        self, targets: list[FamilyLinkTarget], allow: bool
    ) -> bool:
        return await self._async_set_always_allow_toggle(
            targets,
            allow,
            TOGGLE_ALWAYS_ALLOW_DOWNTIME,
            "Successfully changed always allow apps in downtime: %s",
        )

    async def async_allow_always_apps_in_schooltime(
        self, targets: list[FamilyLinkTarget], allow: bool
    ) -> bool:
        return await self._async_set_always_allow_toggle(
            targets,
            allow,
            TOGGLE_ALWAYS_ALLOW_SCHOOLTIME,
            "Successfully changed always allow apps in schooltime: %s",
        )

    async def _async_set_always_allow_toggle(
        self,
        targets: list[FamilyLinkTarget],
        allow: bool,
        toggle_constant: int,
        success_msg: str,
    ) -> bool:
        """Private helper to DRY out downtime/schooltime always-allow toggles."""
        if allow is None:
            raise ValueError("You must provide a boolean value for 'allow'.")

        toggle = 1 if allow else 0

        async def _action(account_id: str):
            url = people_url(account_id, "timeLimit:update")
            payload = json.dumps(
                [
                    None,
                    account_id,
                    [None, None, None, None, [None, None, [[toggle, toggle_constant]]]],
                    None,
                    [1],
                ]
            )
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            targets,
            success_msg,
            _action,
            post_action=None,
        )
