"""Base management class for Google Family Link managers providing wrapper
functions and utilities for iterating over devices and accounts."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr

from custom_components.familylink.client import family_link_http_client, family_manager
from custom_components.familylink.client.time_data_parser import TimeDataParser
from custom_components.familylink.const import (
    DOMAIN,
    LOGGER_NAME,
)
from custom_components.familylink.exceptions import NetworkError

_LOGGER = logging.getLogger(LOGGER_NAME)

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
        hass: HomeAssistant,
        http_client: family_link_http_client.FamilyLinkHTTPClient,
        time_parser: TimeDataParser,
        family_mng: family_manager.FamilyManager,
    ):
        """Initialize the BaseManager instance.

        Args:
            hass: The Home Assistant core instance.
            http_client: Low-level client for network requests.
            family_mng: HTTP client for family management endpoints.
        """
        self.hass = hass
        self.http_client = http_client
        self.time_data = time_parser
        self.family_manager = family_mng

    async def _async_process_accounts(
        self,
        device_ids: str | list[str],
        success_msg: str,
        action_func: Callable[[str], Coroutine[Any, Any, None]],
        post_action: Callable[[str], Any] | None = None,
    ) -> bool:
        """Private wrapper to handle account iteration, error handling,
        cache clearing, and throttling.

        Args:
            device_ids: A single device/child ID, a comma-separated string of IDs,
            a list of IDs, or 'all'.
            success_msg: Log message format string to output if all actions succeed.
            action_func: An async callable taking an account_id string to perform
            the primary operation.
            post_action: Optional callable executed in a finally block per account
            iteration (usually for clearing cache).

        Returns:
            True if all actions completed without a NetworkError, False otherwise.
        """
        account_iterator = await self.async_resolve_account_ids(device_ids)
        is_success = True
        for i, account_id in enumerate(account_iterator):
            try:
                await action_func(account_id)
            except NetworkError as err:
                _LOGGER.error("Operation failed for account_id %s: %s", account_id, err)
                is_success = False
            finally:
                if post_action:
                    if inspect.iscoroutinefunction(post_action):
                        await post_action(account_id)
                    else:
                        post_action(account_id)

            if i != len(account_iterator) - 1:
                await asyncio.sleep(0.1)
        if is_success:
            _LOGGER.info(success_msg, device_ids)
        return is_success

    async def _async_process_devices(
        self,
        device_ids: str | list[str],
        success_msg: str,
        action_func: Callable[[str, str], Coroutine[Any, Any, None]],
        post_action: Callable[[str], Any] | None = None,
    ) -> bool:
        """Private wrapper to handle device iteration, error handling, cache
        clearing, and throttling.

        Args:
            device_ids: A single device/child ID, a comma-separated string of IDs,
              a list of IDs, or 'all'.
            success_msg: Log message format string to output if all actions succeed.
            action_func: An async callable taking (account_id, g_device_id) strings
            to perform the operation.
            post_action: Optional callable executed in a finally block per account
            iteration (usually for clearing cache).

        Returns:
            True if all actions completed without a NetworkError, False otherwise.
        """
        device_iterator = await self.async_resolve_device_ids(device_ids)
        is_success = True
        for i, device in enumerate(device_iterator):
            account_id, g_device_id = device[0], device[1]
            try:
                await action_func(account_id, g_device_id)
            except NetworkError as err:
                _LOGGER.error("Operation failed for device %s: %s", g_device_id, err)
                is_success = False
            finally:
                if post_action:
                    if inspect.iscoroutinefunction(post_action):
                        await post_action(account_id)
                    else:
                        post_action(account_id)

            if i != len(device_iterator) - 1:
                await asyncio.sleep(0.1)
        if is_success:
            _LOGGER.info(success_msg, device_ids)
        return is_success

    async def async_resolve_device_ids(
        self, device_ids: str | list[str]
    ) -> list[tuple[str, str]]:
        """Resolve a device ID, comma-separated IDs, list of IDs, or 'all'
        into a unique list of [account_id, google_device_id] pairs.

        Args:
            device_ids: Target identifier(s) provided via service call.

        Returns:
            A deduplicated list of tuples containing (account_id, google_device_id).

        Raises:
            ServiceValidationError: If input validation fails or no valid devices can be resolved.
        """
        if not device_ids:
            raise ServiceValidationError("A device ID must be supplied.")

        if isinstance(device_ids, str):
            device_id_list = [d.strip() for d in device_ids.split(",") if d.strip()]
        elif isinstance(device_ids, list):
            device_id_list = [str(d).strip() for d in device_ids if str(d).strip()]
        else:
            raise ServiceValidationError(
                "Device IDs must be a string, comma-separated string, or a list."
            )

        if not device_id_list:
            raise ServiceValidationError("No valid device IDs provided.")

        # Use a set of tuples to automatically handle deduplication
        resolved_pairs = set()

        # Check for the 'all' keyword
        if any(item.lower() == "all" for item in device_id_list):
            children = await self.family_manager.async_get_all_supervised_children()
            for child in children:
                child_id = child["id"]
                childs_devices = self.get_google_device_ids_from_child_id(child_id)
                for g_device_id in childs_devices:
                    resolved_pairs.add((child_id, g_device_id))
        else:
            for device in device_id_list:
                account_id, g_device_id = self.extract_ids_from_device(
                    device, require_device_id=False
                )
                if not g_device_id:  # Assume this is a child, find all of their devices
                    childs_devices = self.get_google_device_ids_from_child_id(
                        account_id
                    )
                    for g_dev in childs_devices:
                        resolved_pairs.add((account_id, g_dev))
                else:
                    resolved_pairs.add((account_id, g_device_id))

        if not resolved_pairs:
            raise ServiceValidationError(
                "Could not resolve any valid account IDs from the selected devices."
            )
        # Convert back to list of lists for downstream consumption
        return [pair for pair in resolved_pairs]

    async def async_resolve_account_ids(self, device_ids: str | list[str]) -> list[str]:
        """Resolve a device ID, comma-separated IDs, list of IDs, or 'all'
        into a unique list of account IDs.

        Args:
            device_ids: Target identifier(s) provided via service call.

        Returns:
            A deduplicated list of account/child ID strings.

        Raises:
            ServiceValidationError: If inputs are empty, invalidly formatted, or unresolvable.
        """
        if not device_ids:
            raise ServiceValidationError(
                "A device or child ID must be supplied, or use 'all' to apply to all children."
            )

        if isinstance(device_ids, str):
            device_id_list = [d.strip() for d in device_ids.split(",") if d.strip()]
        elif isinstance(device_ids, list):
            device_id_list = [str(d).strip() for d in device_ids if str(d).strip()]
        else:
            raise ServiceValidationError(
                "Device IDs must be a string, comma-separated string, or a list."
            )

        if not device_id_list:
            raise ServiceValidationError("No valid device IDs provided.")

        # Check for the 'all' keyword
        if any(item.lower() == "all" for item in device_id_list):
            children = await self.family_manager.async_get_all_supervised_children()
            return [child["id"] for child in children]

        account_ids = []
        for device in device_id_list:
            account_id, _ = self.extract_ids_from_device(
                device, require_device_id=False
            )
            if account_id and account_id not in account_ids:
                account_ids.append(account_id)

        if not account_ids:
            raise ServiceValidationError(
                "Could not resolve any valid account IDs from the selected devices."
            )

        return account_ids

    def extract_ids_from_device(
        self, ha_device_id: str, require_device_id: bool = True
    ):
        """Extract google_device_id and child_id from Home Assistant entity attributes.

        Args:
            ha_device_id: A device id from Home Assistant, NOT the Google device id.
            require_device_id: If True, raises error if a physical device_id is not
            found; False if you only need the child_id.

        Returns:
            Tuple of (child_id, google_device_id) - google_device_id may be None if account-level.

        Raises:
            ServiceValidationError: If the device cannot be found in the registry or
            lacks required identifiers.
        """

        if not ha_device_id:
            raise ServiceValidationError("Please select a device.")

        # 2. Look up the device in the Home Assistant Device Registry
        dev_reg = dr.async_get(self.hass)
        device_entry = dev_reg.async_get(ha_device_id)
        if not device_entry:
            raise ServiceValidationError("Selected device not found in the registry.")

        # 3. Extract the Google device_id and child_id from the hidden identifiers
        google_device_id = None
        child_id = None
        for identifier in device_entry.identifiers:
            if identifier[0] == DOMAIN:
                _LOGGER.info(identifier)
                parts = identifier[1].split("_", 1)
                if len(parts) == 2:
                    child_id, google_device_id = parts
                elif len(parts) == 1:
                    child_id = parts[0]
                break
        if not child_id:
            raise ServiceValidationError(
                f"Could not extract a Family Link Child ID from device '{device_entry.name}'. "
                "Is it a valid Family Link device?"
            )

        if require_device_id and not google_device_id:
            raise ServiceValidationError(
                f"""The selected device '{device_entry.name}' is an account-level
                 device - probably a child. This specific service requires you to
                 select a physical device (e.g., a phone or tablet)."""
            )
        return child_id, google_device_id

    def get_google_device_ids_from_child_id(self, child_id: str) -> list[str]:
        """Extract all Google device IDs associated with a specific
        child ID from the local Home Assistant Device Registry.

        Args:
            hass: Home Assistant instance.
            child_id: The unique Family Link child account ID.

        Returns:
            A list of physical Google device ID strings linked to the specified child.
        """
        dev_reg = dr.async_get(self.hass)
        google_device_ids = []

        for dev_entry in dev_reg.devices.values():
            for identifier in dev_entry.identifiers:
                if identifier[0] == DOMAIN:
                    parts = identifier[1].split("_", 1)
                    # Check if this identifier belongs to the target child
                    # and has a physical device part
                    if parts[0] == child_id and len(parts) == 2:
                        google_device_ids.append(parts[1])
                        break

        return google_device_ids

    async def async_get_override_id(
        self, account_id: str, device_id: str, override_type: int
    ) -> str:
        """
        Get the most recent override ID for a specific device and override type.
        """
        if (device_id is None) or (account_id is None):
            _LOGGER.error(
                "async_get_override_id: Must supply account_id and device id."
            )
            return None
        if override_type is None:
            _LOGGER.error("async_get_override_id: Must supply override type.")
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
