"""Data update coordinator for Google Family Link integration."""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.helpers.storage import Store
from custom_components.familylink.client.models import FamilyStatus

from .client.api import FamilyLinkClient
from .const import (
    CONF_ENABLE_LOCATION_TRACKING,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DEVICE_LOCK_ACTION,
    DOMAIN,
    LOGGER_NAME,
)


STORAGE_VERSION = 1
STORAGE_KEY = "familylink_dismissed_notifications"
from .exceptions import FamilyLinkException, SessionExpiredError
from .family_link_http_client import FamilyLinkHTTPClient

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyLinkDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching data from the Family Link API."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.entry = entry
        self.client: FamilyLinkClient = None
        self._auth_notification_sent = False  # Only send auth notification once
        self._pending_device_states: dict[str, dict[str, tuple[bool, float]]] = {}
        self._pending_child_states: dict[str, dict[str, tuple[bool, float]]] = {}
        self.data: FamilyStatus = None
        # Get settings from options (runtime changes) or fall back to data (initial config)
        self._location_tracking_enabled = entry.options.get(
            CONF_ENABLE_LOCATION_TRACKING,
            entry.data.get(CONF_ENABLE_LOCATION_TRACKING, False),
        )
        update_interval = entry.options.get(
            CONF_UPDATE_INTERVAL,
            entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
        self.use_first_name = entry.options.get(
            "use_first_names",
            entry.data.get("use_first_names", True),
        )
        self.store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.dismissed_ids = set()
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

    async def async_config_entry_first_refresh(self):
        # Load dismissed IDs from disk on startup
        stored_data = await self.store.async_load()
        if stored_data:
            self.dismissed_ids = set(stored_data.get("dismissed_ids", []))

        self._async_update_data()

        await super().async_config_entry_first_refresh()

    async def _async_update_data(self) -> FamilyStatus:
        """Fetch data from Family Link API."""
        if self.client is None:
            await self._async_setup_client()
        try:
            result = await self.client.async_get_family_state()
            # Reset notification flag on successful fetch (allows new notification if auth fails again later)
            if self._auth_notification_sent:
                self._auth_notification_sent = False
                _LOGGER.debug(
                    "Auth notification flag reset after successful data fetch"
                )
            if result and result.family and result.family.children:
                for child in result.family.children.values():
                    if self.use_first_name:
                        child.name = child.first_name
            self.last_update_success = True
            self.data = result

            google_active_ids = {n.notification_id for n in result.notifications}

            # Remove any dismissed IDs that Google has stopped sending us anyway
            original_count = len(self.dismissed_ids)
            self.dismissed_ids = self.dismissed_ids.intersection(google_active_ids)
            if len(self.dismissed_ids) < original_count:
                await self.store.async_save({"dismissed_ids": list(self.dismissed_ids)})

            return result

        except SessionExpiredError as err:
            # HTTP client already tried to refresh and failed; cookies are dead.
            _LOGGER.error(
                "Session expired and could not be refreshed - re-authentication required"
            )
            self.last_update_success = False
            await self._create_auth_notification()
            raise UpdateFailed(
                "Session expired, please re-authenticate via Family Link Auth add-on"
            ) from err
        except FamilyLinkException as err:
            _LOGGER.error("Error fetching Family Link data: %s", err)
            self.last_update_success = False
            if self.data is not None:
                return self.data

            raise UpdateFailed(f"Error communicating with Family Link: {err}") from err
        except Exception as err:
            _LOGGER.exception("Unexpected error fetching Family Link data")
            self.last_update_success = False
            if self.data is not None:
                return self.data
            raise UpdateFailed(f"Unexpected error: {err}") from err

    async def _async_setup_client(self) -> None:
        """Set up the Family Link client."""
        try:
            http_client = FamilyLinkHTTPClient(hass=self.hass, config=self.entry)
            await http_client.async_authenticate()
            tz_object = dt_util.get_default_time_zone()
            tz_string = tz_object.key
            self.client = FamilyLinkClient(
                http_client=http_client,
                timezone=tz_string,
                locations_enabled=self._location_tracking_enabled,
            )
            _LOGGER.debug("Successfully set up Family Link client")
        except Exception as err:
            _LOGGER.error("Failed to setup Family Link client: %s", err)
            raise

    def set_pending_device_state(
        self, device_id: str, limit_type: str, enabled: bool
    ) -> None:
        """Set optimistic lock state for a device."""
        if device_id not in self._pending_device_states:
            self._pending_device_states[device_id] = {}
        self._pending_device_states[device_id][limit_type] = (enabled, time.time())

    def get_pending_device_state(
        self,
        device_id: str,
        limit_type: str,
    ) -> bool | None:
        """Get valid pending device state (< 5s old), or clean up if expired."""
        device_pending = self._pending_device_states.get(device_id)
        if not device_pending or limit_type not in device_pending:
            return None
        enabled, timestamp = device_pending[limit_type]
        if time.time() - timestamp < 5:
            return enabled
        del device_pending[limit_type]  # expired — clean up
        if not device_pending:
            del self._pending_device_states[device_id]
        return None

    def set_pending_child_state(
        self, child_id: str, limit_type: str, enabled: bool
    ) -> None:
        """Set optimistic state for a child-level restriction."""
        if child_id not in self._pending_child_states:
            self._pending_child_states[child_id] = {}
        self._pending_child_states[child_id][limit_type] = (enabled, time.time())

    def get_pending_child_state(self, child_id: str, limit_type: str) -> bool | None:
        """Get valid pending child state (< 5s old), or clean up if expired."""
        child_pending = self._pending_child_states.get(child_id)
        if not child_pending or limit_type not in child_pending:
            return None
        enabled, timestamp = child_pending[limit_type]
        if time.time() - timestamp < 5.0:
            return enabled
        del child_pending[limit_type]  # Expired
        if not child_pending:  # Remove outer dict if empty
            del self._pending_child_states[child_id]
        return None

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
