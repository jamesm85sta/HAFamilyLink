from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any
from homeassistant.util import dt as dt_util

from custom_components.familylink.const import LOGGER_NAME

from custom_components.familylink.exceptions import NetworkError

if TYPE_CHECKING:
    from .FamilyLinkHTTPClient import FamilyLinkHTTPClient
    from .FamilyManager import FamilyManager

from .utils import people_url

_LOGGER = logging.getLogger(LOGGER_NAME)


class AppUsageManager:
    def __init__(
        self, api_client: FamilyLinkHTTPClient, family_manager: FamilyManager
    ) -> None:
        """Initialize device manager."""
        self.api_client = api_client
        self.family_manager = family_manager

    async def async_get_apps_and_usage(
        self, account_id: str | None = None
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
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        # Google expects multiple capabilities as separate URL parameters
        # ?capabilities=CAPABILITY_APP_USAGE_SESSION&capabilities=CAPABILITY_SUPERVISION_CAPABILITIES
        params = [
            ("capabilities", "CAPABILITY_APP_USAGE_SESSION"),
            ("capabilities", "CAPABILITY_SUPERVISION_CAPABILITIES"),
        ]

        url = people_url(account_id, "appsandusage")

        data = await self.api_client.async_request(
            "GET", url, params=params, content_type="application/json"
        )
        _LOGGER.debug(
            "✓ Fetched usage data: %d apps, %d devices, %d usage sessions",
            len(data.get("apps", [])),
            len(data.get("deviceInfo", [])),
            len(data.get("appUsageSessions", [])),
        )
        return data

    async def async_get_daily_screen_time(
        self,
        account_id: str | None = None,
        target_date: datetime | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Get total screen time for a specific date.

        Args:
                account_id: User ID of the supervised child (optional)
                target_date: Date to get screen time for (defaults to today)
                data: Already-fetched apps and usage data (optional). When provided,
                avoids an extra call to the appsandusage endpoint.

        Returns:
                Dictionary with:
                - total_seconds: Total screen time in seconds
                - formatted: Formatted time string (HH:MM:SS)
                - hours: Hours component
                - minutes: Minutes component
                - seconds: Seconds component
                - app_breakdown: Per-app usage breakdown
        """
        if target_date is None:
            target_date = dt_util.now()

        try:
            if data is None:
                data = await self.async_get_apps_and_usage(account_id)
            total_seconds = 0
            app_breakdown = {}

            all_sessions = data.get("appUsageSessions", [])
            _LOGGER.debug("Found %d total app usage sessions", len(all_sessions))
            if all_sessions:
                _LOGGER.debug("First session example: %s", all_sessions[0])

            for session in all_sessions:
                session_date = session.get("date", {})

                # Check if this session is for the target date
                if (
                    session_date.get("year") == target_date.year
                    and session_date.get("month") == target_date.month
                    and session_date.get("day") == target_date.day
                ):
                    # Extract seconds from "1809.5s" format
                    usage_str = session.get("usage", "0s")
                    try:
                        usage_seconds = float(usage_str.rstrip("s"))
                    except ValueError, TypeError:
                        _LOGGER.debug("Invalid usage format: %s", usage_str)
                        usage_seconds = 0
                    total_seconds += usage_seconds

                    # Track per-app usage
                    package_name = session.get("appId", {}).get(
                        "androidAppPackageName", "unknown"
                    )
                    app_breakdown[package_name] = (
                        app_breakdown.get(package_name, 0) + usage_seconds
                    )

            # Convert to hours, minutes, seconds
            hours = int(total_seconds // 3600)
            minutes = int((total_seconds % 3600) // 60)
            seconds = int(total_seconds % 60)

            _LOGGER.debug(
                "Daily screen time for %s: %02d:%02d:%02d (%d apps, %s total seconds)",
                target_date.date(),
                hours,
                minutes,
                seconds,
                len(app_breakdown),
                total_seconds,
            )
            if not app_breakdown:
                _LOGGER.debug("No app usage data found for %s", target_date.date())
            else:
                pass
                # _LOGGER.debug("App breakdown: %s", app_breakdown)

            return {
                "total_seconds": total_seconds,
                "formatted": f"{hours:02d}:{minutes:02d}:{seconds:02d}",
                "hours": hours,
                "minutes": minutes,
                "seconds": seconds,
                "app_breakdown": app_breakdown,
                "date": target_date.date(),
            }

        except Exception as err:
            _LOGGER.error("Failed to fetch daily screen time: %s", err)
            raise NetworkError(f"Failed to fetch daily screen time: {err}") from err

    async def async_list_all_apps(self, child_id: str, nice_names: bool = True):
        apps_data = await self.async_get_apps_and_usage(child_id)
        all_apps = apps_data.get("apps", [])
        if nice_names:
            return [app.get("title") for app in all_apps if app.get("title")]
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
            await self.api_client.async_request("POST", url, data=payload)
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
                await self.api_client.async_request("POST", url, data=payload)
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
            await self.api_client.async_request("POST", url, data=payload)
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
