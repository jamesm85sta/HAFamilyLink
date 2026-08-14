"""Base management class for Google Family Link managers providing wrapper
functions and utilities for iterating over devices and accounts. This acts as the google hass translation layer."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from custom_components.familylink.client import family_manager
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
        self.time_data = time_parser
        self.family_manager = family_mng
        self.timezone = timezone

    async def _async_process_accounts(
        self,
        targets: list[FamilyLinkTarget],
        success_msg: str,
        action_func: Callable[[str], Coroutine[Any, Any, None]],
        post_action: Callable[[str], Any] | None = None,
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

        for i, target in enumerate(targets):
            try:
                await action_func(target.account_id)
            finally:
                if post_action:
                    if inspect.iscoroutinefunction(post_action):
                        await post_action(target.account_id)
                    else:
                        post_action(target.account_id)

            if i != len(targets) - 1:
                await asyncio.sleep(0.1)
        _LOGGER.info(success_msg, targets)
        return True

    async def _async_process_devices(
        self,
        targets: list[FamilyLinkTarget],
        success_msg: str,
        action_func: Callable[[str, str], Coroutine[Any, Any, None]],
        post_action: Callable[[str], Any] | None = None,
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
        for i, target in enumerate(targets):
            try:
                await action_func(target.account_id, target.device_id)
            finally:
                if post_action:
                    if inspect.iscoroutinefunction(post_action):
                        await post_action(target.account_id)
                    else:
                        post_action(target.account_id)

            if i != len(targets) - 1:
                await asyncio.sleep(0.1)
        _LOGGER.info(success_msg, targets)
        return True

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
