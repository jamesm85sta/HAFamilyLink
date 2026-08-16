"""
Provides the AppUsageManager class for managing Google Family Link app limits,
blocking, and screen time reporting.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from custom_components.familylink.client import (
    base_manager,
)
from custom_components.familylink.client.const import (
    APP_LIMIT_REMOVE,
    APP_LIMIT_UNLIMITED,
    MAX_DAILY_MINUTES,
    TOGGLE_ALWAYS_ALLOW_DOWNTIME,
    TOGGLE_ALWAYS_ALLOW_SCHOOLTIME,
)
from custom_components.familylink.client.models import (
    FamilyLinkTarget,
)

from .utils import people_url

_LOGGER = logging.getLogger(__name__)


class AppUsageManager(base_manager.BaseManager):
    """
    Manager for handling app usage limits, app blocking,
    and retrieving screen time statistics for supervised accounts.
    """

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
                f"""Invalid minutes value: {minutes}. Must be >= 0, APP_LIMIT_UNLIMITED (-2),
                or APP_LIMIT_REMOVE (-1) and less than 1440"""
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
            resolved_pkg_names = await self.app_data._async_resolve_app_names(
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
            self.app_data.clear_cache,
        )

    async def async_allow_always_apps_in_downtime(
        self, targets: list[FamilyLinkTarget], allow: bool
    ) -> bool:
        """Configure whether always-allowed apps can be accessed during bedtime/downtime."""
        return await self._async_set_always_allow_toggle(
            targets,
            allow,
            TOGGLE_ALWAYS_ALLOW_DOWNTIME,
            "Successfully changed always allow apps in downtime: %s",
        )

    async def async_allow_always_apps_in_schooltime(
        self, targets: list[FamilyLinkTarget], allow: bool
    ) -> bool:
        """Configure whether always-allowed apps can be accessed during school time."""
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
