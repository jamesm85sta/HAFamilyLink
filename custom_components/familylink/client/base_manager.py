"""Base management class for Google Family Link managers providing wrapper
functions and utilities for iterating over devices and accounts. This acts as the google hass translation layer."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from custom_components.familylink.client import family_manager
from custom_components.familylink.client.app_data import AppUsageData
from custom_components.familylink.client.exceptions import (
    CapabilityUnsupportedError,
    NoCapableDevicesError,
)
from custom_components.familylink.client.models import FamilyLinkTarget
from custom_components.familylink.client.time_data_parser import TimeDataParser

from .models import HTTPClientProtocol

_LOGGER = logging.getLogger(__name__)

##################################################
# TEMPLATES
#################################################
# async def account_level_function(self, device_ids: str | list[str]) -> bool:
#     """ account level template"""
#     async def _action(account_id: str):
#         action_func

#     return await self._async_process_accounts(
#         device_ids,
#         "Successfully enabled daily limit for devices: %s",
#         _action,
#         wrap_up_func,
#     )

# async def device_function(self,device_ids: str | list[str]) -> bool:
#     """device level template"""
#     async def _action(account_id: str, g_device_id: str):
#         action_func
#     return await self._async_process_devices(
#         device_ids,
#         "Successfully applied daily limit for today: %s",
#         _action,
#         wrap_up_func,
#     )


class BaseManager:
    """Base manager providing shared execution wrappers
    for target resolution, throttling, and error handling."""

    def __init__(
        self,
        http_client: HTTPClientProtocol,
        app_data: AppUsageData,
        time_parser: TimeDataParser,
        family_mng: family_manager.FamilyManager,
        timezone: str = "UTC",
    ):
        """Initialize the BaseManager instance.
        Args:
            http_client: Low-level client for network requests.
            family_mng: HTTP client for family management endpoints.
        """
        self.http_client = http_client
        self.app_data = app_data
        self.time_data = time_parser
        self.family_manager = family_mng
        self.timezone = timezone

    async def _async_process_accounts(
        self,
        targets: list[FamilyLinkTarget],
        success_msg: str,
        action_func: Callable[[str], Coroutine[Any, Any, None]],
        post_action: Callable[[str], Any] | None = None,
        required_capabilities: str | list[str] | None = None,
        match_any: bool = False,
    ) -> bool:
        """Private wrapper to handle account iteration, error handling,
        cache clearing, and throttling.

        Args:
            targets: List of home assistant targets for the action.
            success_msg: Log message format string to output if all actions succeed.
            action_func: An async callable taking an account_id string to perform
            the primary operation.
            post_action: Optional callable executed in a finally block per account
            iteration (usually for clearing cache).

        Returns:
            True if all actions completed.
        """
        req_caps = (
            [required_capabilities]
            if isinstance(required_capabilities, str)
            else (required_capabilities or [])
        )

        succeeded: list[str] = []
        unsupported: list[str] = []

        for i, target in enumerate(targets):
            capabilities = await self.app_data.async_get_account_capabilties(
                target.account_id
            )
            if not req_caps:
                capable = True
            elif match_any:
                capable = len(set(capabilities).intersection(req_caps)) > 0
            else:
                capable = set(req_caps).issubset(capabilities)
            if not capable:
                _LOGGER.warning(
                    "Skipping account %s: No devices support capabilities %s",
                    target.account_id,
                    req_caps,
                )
                unsupported.append(target.account_id)
                continue
            try:
                await action_func(target.account_id)
                succeeded.append(target.account_id)
            finally:
                if post_action:
                    if inspect.iscoroutinefunction(post_action):
                        await post_action(target.account_id)
                    else:
                        post_action(target.account_id)

            if i != len(targets) - 1:
                await asyncio.sleep(0.1)

        if targets and not succeeded and unsupported:
            raise NoCapableDevicesError(unsupported, req_caps)
        if succeeded:
            _LOGGER.info(success_msg, succeeded)
        return bool(succeeded)

    async def _async_process_devices(
        self,
        targets: list[FamilyLinkTarget],
        success_msg: str,
        action_func: Callable[[str, str], Coroutine[Any, Any, None]],
        post_action: Callable[[str], Any] | None = None,
        required_capabilities: str | list[str] | None = None,
        match_any: bool = False,
    ) -> bool:
        """Private wrapper to handle device iteration, error handling, cache
        clearing, and throttling.

        Args:
            targets: List of home assistant targets for the action.
            success_msg: Log message format string to output if all actions succeed.
            action_func: An async callable taking (account_id, g_device_id) strings
            to perform the operation.
            post_action: Optional callable executed in a finally block per account
            iteration (usually for clearing cache).

        Returns:
            True if all actions completed.
        """
        req_caps = (
            [required_capabilities]
            if isinstance(required_capabilities, str)
            else (required_capabilities or [])
        )

        succeeded: list[str] = []
        unsupported: list[str] = []
        for i, target in enumerate(targets):
            device_id = target.device_id
            account_id = target.account_id
            capabilities = await self.app_data.async_get_device_capabilities(
                account_id, device_id
            )
            if not req_caps:
                capable = True
            elif match_any:
                capable = len(set(capabilities).intersection(req_caps)) > 0
            else:
                capable = set(req_caps).issubset(capabilities)
            if not capable:
                _LOGGER.warning(
                    "Skipping device %s (%s): Missing required capabilities %s (Has: %s)",
                    device_id,
                    account_id,
                    req_caps,
                    capabilities,
                )
                unsupported.append(device_id)
                continue
            try:
                await action_func(account_id, device_id)
                succeeded.append(device_id)
            finally:
                if post_action:
                    if inspect.iscoroutinefunction(post_action):
                        await post_action(account_id)
                    else:
                        post_action(account_id)

            if i != len(targets) - 1:
                await asyncio.sleep(0.1)

        if targets and not succeeded and unsupported:
            raise CapabilityUnsupportedError(unsupported, req_caps)

        if succeeded:
            if unsupported:
                _LOGGER.info(
                    "%s (Skipped unsupported devices: %s)",
                    success_msg % succeeded,
                    unsupported,
                )
            else:
                _LOGGER.info(success_msg, succeeded)

        return bool(succeeded)

    async def _async_get_override_id(
        self, account_id: str, device_id: str, override_type: int
    ) -> str | None:
        """
        Get the most recent override ID for a specific device and override type.
        """
        if (device_id is None) or (account_id is None):
            _LOGGER.debug(
                "async_get_override_id: Must supply account_id and device id."
            )
            return None
        if override_type is None:
            _LOGGER.debug("async_get_override_id: Must supply override type.")
            return None

        time_data = await self.time_data.get_schedule(account_id)
        if not time_data or not time_data.overrides:
            return None

        overrides = time_data.overrides

        most_recent = None
        applied_epoch = -1
        for override in overrides:
            if (
                override.override_type == override_type
                and applied_epoch < override.applied_epoch_ms
                and override.device_id == device_id
            ):
                most_recent = override
                applied_epoch = override.applied_epoch_ms

        if most_recent:
            return most_recent.override_id
