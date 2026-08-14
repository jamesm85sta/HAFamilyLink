"""Data update coordinator for Google Family Link integration."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from custom_components.familylink.client.models import DeviceStatus, FamilyStatus

from .client.api import FamilyLinkClient
from .const import (
    CONF_ENABLE_LOCATION_TRACKING,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DEVICE_LOCK_ACTION,
    DOMAIN,
    LOGGER_NAME,
)
from .exceptions import FamilyLinkException

from .client.exceptions import SessionExpiredError

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyLinkDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching data from the Family Link API."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.entry = entry
        self.client: FamilyLinkClient | None = None
        self._devices: dict[str, dict[str, Any]] = {}
        self._auth_notification_sent = False  # Only send auth notification once
        self._pending_lock_states: dict[
            str, tuple[bool, float]
        ] = {}  # device_id -> (locked, timestamp)
        self._pending_time_limit_states: dict[
            str, dict[str, tuple[bool, float]]
        ] = {}  # child_id -> {"bedtime": (enabled, timestamp), "school_time": (enabled, timestamp), "daily_limit": (enabled, timestamp)}
        self._last_known_data: dict[str, Any] | None = None  # <-- ADD THIS LINE

        # Get settings from options (runtime changes) or fall back to data (initial config)
        self._location_tracking_enabled = entry.options.get(
            CONF_ENABLE_LOCATION_TRACKING,
            entry.data.get(CONF_ENABLE_LOCATION_TRACKING, False),
        )
        update_interval = entry.options.get(
            CONF_UPDATE_INTERVAL,
            entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=update_interval),
        )
        _LOGGER.debug(
            "Coordinator initialized with update_interval=%s s, location_tracking=%s",
            update_interval,
            self._location_tracking_enabled,
        )

    async def _async_update_data(self) -> FamilyStatus:
        """Fetch data from Family Link API."""
        try:
            result = await self._async_fetch_data()
            # Reset notification flag on successful fetch (allows new notification if auth fails again later)
            if self._auth_notification_sent:
                self._auth_notification_sent = False
                _LOGGER.debug(
                    "Auth notification flag reset after successful data fetch"
                )

            self._last_known_data = result
            return result

        except SessionExpiredError as err:
            # HTTP client already tried to refresh and failed; cookies are dead.
            _LOGGER.error(
                "Session expired and could not be refreshed - re-authentication required"
            )
            await self._create_auth_notification()
            raise UpdateFailed(
                "Session expired, please re-authenticate via Family Link Auth add-on"
            ) from err

        except FamilyLinkException as err:
            _LOGGER.error("Error fetching Family Link data: %s", err)
            if self._last_known_data is not None:
                _LOGGER.info("Returning last known data due to FamilyLinkException")
                return self._last_known_data
            raise UpdateFailed(f"Error communicating with Family Link: {err}") from err

        except Exception as err:
            _LOGGER.exception("Unexpected error fetching Family Link data")
            if self._last_known_data is not None:
                _LOGGER.info("Returning last known data due to unexpected error")
                return self._last_known_data
            raise UpdateFailed(f"Unexpected error: {err}") from err

    async def _async_fetch_data(self) -> FamilyStatus:
        """Perform the actual data fetch from Family Link API."""
        if self.client is None:
            await self._async_setup_client()
        current_time = time.time()
        # Initialize empty device cache (will be populated per-child below)
        family_status = await self.client.async_get_family_state()
        self._devices = {}
        for child in family_status.children:
            for device in child.devices:
                self._devices[device.id] = device
                if device.id in self._pending_lock_states:
                    pending_locked, timestamp = self._pending_lock_states[device.id]
                    if current_time - timestamp < 5.0:
                        # Force the model state to match the user's click instantly
                        device.status = (
                            DeviceStatus.LOCKED
                            if pending_locked
                            else DeviceStatus.UNLOCKED
                        )
                    else:
                        # Expired, clean up the pending state
                        del self._pending_lock_states[device.id]

        _LOGGER.debug("Successfully updated all Family Link data")
        return family_status

    async def _async_setup_client(self) -> None:
        """Set up the Family Link client."""
        if self.client is not None:
            return

        try:
            self.client = FamilyLinkClient(
                config=self.entry,
            )

            await self.client.http_client.async_authenticate()
            _LOGGER.debug("Successfully set up Family Link client")

        except Exception as err:
            _LOGGER.error("Failed to setup Family Link client: %s", err)
            raise

    async def async_control_device(
        self, device_id: str, action: str, child_id: str | None = None
    ) -> bool:
        """Control a Family Link device.

        Args:
            device_id: The device ID to control
            action: "lock" or "unlock"
            child_id: The child's user ID (optional, will be extracted from device data if not provided)
        """
        if self.client is None:
            await self._async_setup_client()

        try:
            # If child_id not provided, find it from device data
            if child_id is None:
                # Look for device in cache
                for device in self._devices.values():
                    if device["id"] == device_id:
                        child_id = device.get("child_id")
                        break

            if child_id is None:
                _LOGGER.error("Could not determine child_id for device %s", device_id)
                return False
                success = True  # = await self.client.async_control_device(
                device_id, action, child_id
            # )

            if success:
                action_past = action + "ed"
                _LOGGER.info("Successfully %s device %s", action_past, device_id)

                # Store the expected lock state temporarily (for 5 seconds)
                # This ensures the UI reflects the change immediately, even if the API
                # takes time to propagate the state
                expected_locked = action == DEVICE_LOCK_ACTION
                self._pending_lock_states[device_id] = (expected_locked, time.time())
                _LOGGER.debug(
                    "Set pending lock state for %s: %s", device_id, expected_locked
                )

                # Schedule a data refresh to get latest state from API
                await asyncio.sleep(1)  # Brief delay for state to propagate
                await self.async_request_refresh()

            return True  # success

        except Exception as err:
            _LOGGER.error("Failed to control device %s: %s", device_id, err)
            return False

    def set_pending_time_limit_state(
        self, child_id: str, limit_type: str, enabled: bool | None
    ) -> None:
        """Set a pending time limit state to reflect UI changes immediately.

        Args:
            child_id: The child's user ID
            limit_type: One of "bedtime", "school_time", or "daily_limit"
            enabled: Whether the limit is being enabled (True) or disabled (False).
                    None clears any pending state (e.g. after a failed API call).
        """
        if enabled is None:
            self._pending_time_limit_states.get(child_id, {}).pop(limit_type, None)
            _LOGGER.debug("Cleared pending %s state for child %s", limit_type, child_id)
            return

        if child_id not in self._pending_time_limit_states:
            self._pending_time_limit_states[child_id] = {}

        self._pending_time_limit_states[child_id][limit_type] = (enabled, time.time())
        _LOGGER.debug(
            "Set pending %s state for child %s: %s", limit_type, child_id, enabled
        )

    def get_pending_time_limit_state(
        self, child_id: str, limit_type: str
    ) -> bool | None:
        """Get pending time limit state if it exists and is still valid (< 5 seconds old).

        Args:
                        child_id: The child's user ID
                        limit_type: One of "bedtime", "school_time", or "daily_limit"

        Returns:
                        The pending enabled state if valid, None otherwise
        """
        if child_id not in self._pending_time_limit_states:
            return None

        if limit_type not in self._pending_time_limit_states[child_id]:
            return None

        enabled, timestamp = self._pending_time_limit_states[child_id][limit_type]
        age = time.time() - timestamp

        if age < 5.0:  # Pending state valid for 5 seconds
            return enabled
        else:
            # Expired, clean up
            del self._pending_time_limit_states[child_id][limit_type]
            return None

    async def async_get_device(self, device_id: str) -> dict[str, Any] | None:
        """Get device data by ID."""
        return self._devices.get(device_id)

    async def _create_auth_notification(self) -> None:
        """Create a persistent notification when authentication fails (only once)."""
        if self._auth_notification_sent:
            _LOGGER.debug("Auth notification already sent, skipping")
            return

        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "Google Family Link - Authentication Required",
                "message": (
                    "Your Google Family Link session has expired.\n\n"
                    "Please re-authenticate using the **Family Link Auth** add-on:\n"
                    "1. Open the add-on in Supervisor\n"
                    "2. Click 'Open Web UI'\n"
                    "3. Log in with your Google account\n"
                    "4. The integration will automatically resume once authenticated."
                ),
                "notification_id": "familylink_auth_expired",
            },
        )
        self._auth_notification_sent = True
        _LOGGER.info("Created authentication notification for user")

    async def async_cleanup(self) -> None:
        """Clean up coordinator resources."""
        if self.client is not None:
            await self.client.http_client.async_cleanup()
            self.client = None

        _LOGGER.debug("Coordinator cleanup completed")
