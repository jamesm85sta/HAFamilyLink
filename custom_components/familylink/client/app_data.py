import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .api_cache import APICache
from .const import (
    APP_DATA_CACHE_TTL,
    SCREEN_TIME_QUERY_BUFFER_DAYS,
)
from .models import (
    App,
    AppsAndUsage,
    AppUsage,
    DailyUsage,
    DeviceInfo,
    HTTPClientProtocol,
    ScreenTimeReport,
)
from .utils import get_short_app_name, people_url

_LOGGER = logging.getLogger(__name__)


class AppUsageData:
    def __init__(
        self,
        http_client: HTTPClientProtocol,
        timezone: str,
    ) -> None:
        """Initialize the AppUsageManager.

        Args:
            http_client: Low-level client for network requests.
            family_manager: HTTP client for family management endpoints.
        """

        self.http_client = http_client

        self.timezone = timezone

        self._app_data_cache = APICache(
            http_client=self.http_client,
            params=[
                ("capabilities", "CAPABILITY_APP_USAGE_SESSION"),
                ("capabilities", "CAPABILITY_SUPERVISION_CAPABILITIES"),
            ],
            default_ttl=APP_DATA_CACHE_TTL,
            content_type="application/json",
            parser=parse_app_and_use_payload,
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
    ) -> AppsAndUsage:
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
            return AppsAndUsage()
        url = people_url(child_id, "appsandusage")
        data = await self._app_data_cache.get(url)
        if data and data.app_usage:
            for use in data.app_usage:
                app_obj = data.apps.get(use.package)
                use.app_name = app_obj.title if app_obj else use.package
                if app_obj and app_obj.short_name:
                    use.short_name = app_obj.short_name
                else:
                    use.short_name = get_short_app_name(use.app_name)
        return data

    async def async_get_device_capabilities(self, child_id, device_id) -> list[str]:
        data = await self.async_get_apps_and_usage(child_id)
        device_data = data.device_info.get(device_id, None)
        if not device_data:
            _LOGGER.error("device capabilities not found.")
            return []
        return device_data.capabilities or []

    async def async_get_account_capabilities(self, child_id) -> list[str]:
        data = await self.async_get_apps_and_usage(child_id)
        capabilities = set()
        if not data.device_info:
            _LOGGER.error("device capabilities not found.")
            return []
        for device_data in data.device_info.values():
            if device_data.capabilities:
                capabilities.update(device_data.capabilities)
        return list(capabilities)

    async def async_get_this_week_screen_time(
        self,
        child_id: str,
        device_id: str | None = None,
    ) -> ScreenTimeReport | None:
        """Retrieve screen time data for the current week starting from Monday.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = end_date - timedelta(days=end_date.weekday())
        return await self.async_get_screen_time(
            child_id,
            start_date,
            end_date,
            device_id,
        )

    async def async_get_rolling_7_days_screen_time(
        self,
        child_id: str,
        device_id: str | None = None,
    ) -> ScreenTimeReport | None:
        """Retrieve screen time data for the previous 7 rolling days.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = end_date - timedelta(days=7)
        return await self.async_get_screen_time(
            child_id,
            start_date,
            end_date,
            device_id,
        )

    async def async_get_month_screen_time(
        self,
        child_id: str,
        device_id: str | None = None,
    ) -> ScreenTimeReport | None:
        """Retrieve screen time data for the current month starting from the 1st.

        Args:
        child_id: the google id representing the child
        device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = datetime.now(ZoneInfo(self.timezone)).replace(day=1)
        return await self.async_get_screen_time(
            child_id,
            start_date,
            end_date,
            device_id,
        )

    async def async_get_all_data_screen_time(
        self,
        child_id: str,
        device_id: str | None = None,
    ) -> ScreenTimeReport:
        """Retrieve screen time data for the maximum allowed 30-day historical window.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
        """
        end_date = datetime.now(ZoneInfo(self.timezone))
        start_date = end_date - timedelta(days=30)
        return await self.async_get_screen_time(
            child_id,
            start_date,
            end_date,
            device_id,
        )

    async def async_get_daily_screen_time(
        self,
        child_id: str,
        device_id: str | None = None,
        target_date: datetime | None = None,
    ) -> ScreenTimeReport | None:
        """Retrieve screen time data for a single specific date.

        Args:
            child_id: the google id representing the child
            device_id: The google id representing the device(optional).
            target_date: The specific date to query. Defaults to today if None.
        """
        if not target_date:
            target_date = datetime.now(ZoneInfo(self.timezone))
        return await self.async_get_screen_time(
            child_id,
            target_date,
            target_date,
            device_id,
        )

    async def async_get_screen_time(
        self,
        child_id: str,
        start_date: datetime,
        end_date: datetime,
        device_id: str | None = None,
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
        total_seconds = 0
        app_breakdown = {}

        all_sessions = data.app_usage
        # _LOGGER.debug("Found %d total app usage sessions", len(all_sessions))
        daily_data = {}
        for session in all_sessions:
            if device_id and session.device_id != device_id:
                continue
            try:
                session_date = date(session.year, session.month, session.day)
            except ValueError, TypeError:
                # Safely skip this session if Google returns incomplete date data
                _LOGGER.debug("Skipping session due to invalid date data: %s", session)
                continue
            # Check if this session is for the target date
            if start_boundary <= session_date <= end_boundary:
                # Extract seconds from "1809.5s" format
                total_seconds += session.time_spent_seconds

                # Track per-app usage
                app_obj = data.apps.get(session.package)
                app_name = (
                    app_obj.short_name
                    if app_obj and app_obj.short_name
                    else session.package
                )
                app_breakdown[app_name] = (
                    app_breakdown.get(app_name, 0.0) + session.time_spent_seconds
                )
                if session_date not in daily_data:
                    daily_data[session_date] = DailyUsage(0.0, {})

                day_data = daily_data[session_date]
                daily_data[session_date].total_seconds += session.time_spent_seconds
                daily_data[session_date].app_breakdown[app_name] = (
                    day_data.app_breakdown.get(app_name, 0.0)
                    + session.time_spent_seconds
                )

        return ScreenTimeReport(
            start_date=start_boundary,
            end_date=end_boundary,
            total_seconds=total_seconds,
            app_breakdown=app_breakdown,
            daily_data=daily_data,
        )

    async def async_list_all_apps(
        self,
        child_id: str,
        nice_names: bool = True,
        short_name: bool = False,
        app_filter: str = "all",
    ):
        """Retrieve a list of installed apps for a child, optionally
        filtered by supervision state."""
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = list(apps_data.apps.values())

        if app_filter == "blocked":
            filtered_apps = [app for app in all_apps if app.is_blocked]
        elif app_filter == "always_allow":
            filtered_apps = [
                app for app in all_apps if not app.is_blocked and app.is_always_allowed
            ]
        elif app_filter == "time_limited":
            filtered_apps = [
                app for app in all_apps if not app.is_blocked and app.has_daily_limit
            ]
        else:
            filtered_apps = all_apps

        if short_name:
            return [app.short_name for app in filtered_apps]
        if nice_names:
            return [app.title for app in filtered_apps]
        return [app.package_name for app in filtered_apps]

    async def _async_resolve_app_names(
        self, child_id: str, apps: str | list[str]
    ) -> str | list[str]:
        """Resolve app package names from human-readable titles using the cached model."""
        apps_data = await self.async_get_apps_and_usage(child_id)
        _LOGGER.debug(type(apps))
        if isinstance(apps, list) and len(apps) == 1:
            apps = apps[0].split(",")

        if isinstance(apps, str):
            apps = [apps.split()]

        else:
            app_list = apps if isinstance(apps, list) else []

        # Extract the list of App objects from the dictionary
        all_installed_apps = list(apps_data.apps.values())
        resolved_list = []
        for query in app_list:
            if not query:
                continue

            # 1. Keep raw package names intact (e.g., com.whatsapp)
            if "." in query and " " not in query:
                resolved_list.append(query)
                continue

            search_term = query.strip().lower()
            exact_match = None
            partial_matches = []

            # 2. Iterate and apply smart matching
            for app_obj in all_installed_apps:
                # Use short_name if available, fallback to title
                target_name = [app_obj.short_name.lower(), app_obj.title.lower()]

                if search_term in target_name:
                    exact_match = app_obj.package_name
                    break

                # Exact match for tiny names (under 3 characters)
                if len(search_term) >= 3 and search_term in target_name[1]:
                    partial_matches.append((app_obj.title, app_obj.package_name))

            if exact_match:
                resolved_list.append(exact_match)
            elif partial_matches:
                if len(partial_matches) == 1:
                    resolved_list.append(partial_matches[0][1])
                else:
                    conflicting_titles = ", ".join(
                        [title for title, pkg in partial_matches]
                    )
                    _LOGGER.error(
                        "Ambiguous app request: '%s' matched multiple apps: %s",
                        query,
                        conflicting_titles,
                    )
                    raise ValueError(
                        f"Ambiguous request: '{query}' matches multiple apps ({conflicting_titles}). Please provide a more exact name."
                    )
            else:
                _LOGGER.error("App name resolution failed for query: '%s'", query)
                raise ValueError(
                    f"Could not resolve '{query}' to an installed app on this device."
                )

        if isinstance(apps, str):
            return resolved_list[0] if resolved_list else ""
        return resolved_list

    async def _async_resolve_package_names(self, child_id: str, pkgs: str | list):
        """Resolve human-readable titles from app package names safely with fallback handling.

        Args:
            child_id: User ID of the supervised child.
            apps: A single package name string or list of package name strings.
        """
        apps_data = await self.async_get_apps_and_usage(child_id)
        return_as_string = isinstance(pkgs, str)
        if return_as_string:
            if not pkgs.strip():
                return ""
            pkg_list = [pkgs]
        else:
            pkg_list = pkgs if isinstance(pkgs, list) else []
        resolved_list = [apps_data.get_title_by_package(pkg) or pkg for pkg in pkg_list]
        if return_as_string:
            return resolved_list[0] if resolved_list else ""
        return resolved_list


def parse_app_and_use_payload(data: dict) -> AppsAndUsage:
    """Parse the raw apps and usage API response dictionary into a
    structured AppsAndUsage dataclass."""
    apps_and_usage = AppsAndUsage()

    apps = data.get("apps", [])
    for app in apps:
        package = app.get("packageName", "unknown")
        if package == "unknown":
            _LOGGER.debug("unknown package detected")
        apps_and_usage.apps[package] = App(
            package_name=package,
            title=app.get("title", "unknown"),
            short_name=get_short_app_name(app.get("title", "unknown")),
            icon_url=app.get("iconUrl", "unknown"),
            supervision_setting=app.get("supervisionSetting", None),
            supervision_capabilities=app.get("supervisionCapabilities"),
            no_ads=app.get("adSupportStatus", "") == "noAds",
            device_ids=app.get("deviceIds"),
            in_app_purchases=(app.get("iapSupportStatus") != "noIap"),
        )
    devices = data.get("deviceInfo", [])
    for device in devices:
        device_id = device.get("deviceId")
        try:
            last_activity_int = None
            last_activity = device.get("lastActivityTimeMillis", 0)
            if (
                isinstance(last_activity, str) and last_activity.isdigit()
            ) or isinstance(last_activity, (int, float)):
                last_activity_int = int(last_activity)
        except TypeError, ValueError:
            _LOGGER.debug(
                "async_get_apps_and_usage: unable to get device last activity."
            )
        apps_and_usage.device_info[device_id] = DeviceInfo(
            device_id=device_id,
            model=(device.get("displayInfo") or {}).get("model", "unknown"),
            name=(device.get("displayInfo") or {}).get("friendlyName", "unknown"),
            last_activity_time_millis=last_activity_int,
            capabilities=(device.get("capabilityInfo") or {}).get("capabilities", []),
        )
    uses = data.get("appUsageSessions", [])
    for use in uses:
        usage_str = use.get("usage", "")
        try:
            usage_seconds = float(usage_str.rstrip("s"))
        except ValueError, TypeError:
            _LOGGER.debug("Invalid usage format: %s", usage_str)
            usage_seconds = 0
        device = (apps_and_usage.device_info.get("deviceMudId") or {}).get(
            "name", "unknown"
        )
        apps_and_usage.app_usage.append(
            AppUsage(
                package=(use.get("appId") or {}).get(
                    "androidAppPackageName", "unknown"
                ),
                device=device,
                time_spent_seconds=usage_seconds,
                device_id=use.get("deviceMudId", ""),
                year=(use.get("date") or {}).get("year", 0),
                month=(use.get("date") or {}).get("month", 0),
                day=(use.get("date") or {}).get("day", 0),
            )
        )
    return apps_and_usage
