"""Device manager for Google Family Link integration."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from custom_components.familylink.const import (
    DEVICE_LOCK_ACTION,
    DEVICE_RING_ACTION_CODE,
    DEVICE_UNLOCK_ACTION,
    LOGGER_NAME,
)
from custom_components.familylink.exceptions import DeviceControlError, NetworkError

if TYPE_CHECKING:
    from .family_link_http_client import FamilyLinkHTTPClient
    from .family_manager import FamilyManager

from .const import BASE_URL
from .utils import people_url, validate_id

_LOGGER = logging.getLogger(LOGGER_NAME)


class DeviceManager:
    # LocationRefreshMode enum values for the kidsmanagement location endpoint.
    # Google changed this field to reject the string names ("REFRESH" /
    # "DO_NOT_REFRESH") and now only accepts the numeric enum values, so the
    # string form returns HTTP 400 "Invalid value at 'location_refresh_mode'".
    LOCATION_REFRESH_MODE_DO_NOT_REFRESH = "1"
    LOCATION_REFRESH_MODE_REFRESH = "2"

    def __init__(
        self, api_client: FamilyLinkHTTPClient, family_manager: FamilyManager
    ) -> None:
        """Initialize device manager."""
        self.api_client = api_client
        self.family_manager = family_manager

    async def async_control_device(
        self, device_id: str, action: str, child_id: str | None = None
    ) -> bool:
        """Control a Family Link device (lock/unlock).

        Uses the timeLimitOverrides:batchCreate endpoint discovered from browser DevTools.

        Args:
                device_id: Device ID to control
                action: "lock" or "unlock"
                child_id: Child's user ID (optional, will use first supervised child if not provided)

        Returns:
                True if successful, False otherwise
        """
        if action not in [DEVICE_LOCK_ACTION, DEVICE_UNLOCK_ACTION]:
            raise DeviceControlError(f"Invalid action: {action}")
        # Get supervised child account ID
        if child_id is None:
            account_id = await self.family_manager.async_get_supervised_child_id()
        else:
            account_id = child_id

        url = people_url(account_id, "timeLimitOverrides:batchCreate")

        # Action codes discovered from browser DevTools:
        # Code 1 = LOCK (verrouiller)
        # Code 4 = UNLOCK (déverrouiller)
        action_code = 1 if action == DEVICE_LOCK_ACTION else 4
        # Payload format from browser: [null, account_id, [[null, null, action_code, device_id]], [1]]
        payload = json.dumps(
            [None, account_id, [[None, None, action_code, device_id]], [1]]
        )

        _LOGGER.debug("Requesting device %s: POST %s", action, url)
        _LOGGER.debug("Payload: %s", payload)

        try:
            data = await self.api_client.async_request("POST", url, data=payload)
            _LOGGER.debug("Device control response: %s", data)
            _LOGGER.info("Successfully %sed device %s", action, device_id)
            return True
        except NetworkError:
            return False

    async def async_ring_device(
        self, device_id: str, child_id: str | None = None
    ) -> bool:
        """Ring a Family Link device (make it sound to help locate it).

        Uses the devices/{device_id}:executeRemoteAction endpoint with action
        code 2 (ring), discovered from the Family Link web UI.

        Args:
                device_id: Device ID to ring
                child_id: Child's user ID (optional, defaults to first supervised child)

        Returns:
                True if the ring command was accepted, False otherwise
        """

        validate_id(device_id, "device_id")

        # Get supervised child account ID
        if child_id is None:
            account_id = await self.family_manager.async_get_supervised_child_id()
        else:
            account_id = child_id

        # Payload format from the web UI:
        # [null, account_id, device_id, [<action_code>, null, device_id, 0]]
        payload = json.dumps(
            [
                None,
                account_id,
                device_id,
                [DEVICE_RING_ACTION_CODE, None, device_id, 0],
            ]
        )

        url = people_url(account_id, f"devices/{device_id}:executeRemoteAction")
        _LOGGER.debug("Requesting device ring: POST %s", url)
        _LOGGER.debug("Payload: %s", payload)

        try:
            data = await self.api_client.async_request("POST", url, data=payload)
            _LOGGER.debug("Device ring response: %s", data)
            _LOGGER.info("Successfully rang device %s", device_id)
            return True
        except NetworkError:
            return False

    async def async_get_location(
        self, account_id: str | None = None, refresh: bool = False
    ) -> dict[str, Any] | None:
        """Get location data for a supervised child.

        Args:
                account_id: User ID of the supervised child (optional)
                refresh: If True, request fresh location from device (uses more battery)
                If False, return cached location from Google servers

        Returns:
                Dictionary with location data:
                - latitude: Latitude coordinate
                - longitude: Longitude coordinate
                - accuracy: GPS accuracy in meters
                - timestamp: Location timestamp in milliseconds
                - timestamp_iso: ISO formatted timestamp
                - place_id: ID of the saved place (if in a known location)
                - place_name: Name of the saved place (e.g., "Maison")
                - place_address: Address of the saved place
                - source_device_id: Device ID that provided the location
                - battery level
                Or None if location is not available
        """
        if account_id is None:
            account_id = await self.family_manager.async_get_supervised_child_id()
        validate_id(account_id, "account_id")

        url = f"{BASE_URL}/families/mine/location/{account_id}"
        params = [
            (
                "locationRefreshMode",
                self.LOCATION_REFRESH_MODE_REFRESH
                if refresh
                else self.LOCATION_REFRESH_MODE_DO_NOT_REFRESH,
            ),
            ("supportedConsents", "SUPERVISED_LOCATION_SHARING"),
        ]
        _LOGGER.debug(
            "Fetching location for child %s (refresh=%s)", account_id, refresh
        )
        data = await self.api_client.async_request(
            "GET", url, params=params, allow_404=True
        )

        _LOGGER.debug("Location response: %s", str(data)[:500])

        # Parse the protobuf-like JSON response
        # Structure: [[null, timestamp], [child_id, status, [location_data], ...]]
        if not isinstance(data, list) or len(data) < 2:
            _LOGGER.warning("Unexpected location response structure: %s", data)
            return None

        child_data = data[1] if len(data) > 1 else None
        if not isinstance(child_data, list) or len(child_data) < 3:
            _LOGGER.warning("No location data in response for child %s", account_id)
            return None

        location_array = child_data[2] if len(child_data) > 2 else None
        if not isinstance(location_array, list) or len(location_array) < 2:
            _LOGGER.warning("Invalid location array for child %s", account_id)
            return None

        # Extract coordinates [lat, lng]
        coords = location_array[0] if len(location_array) > 0 else None
        if not isinstance(coords, list) or len(coords) < 2:
            _LOGGER.warning("Invalid coordinates for child %s", account_id)
            return None

        latitude = coords[0]
        longitude = coords[1]

        # Extract timestamp (milliseconds)
        timestamp_ms = location_array[1] if len(location_array) > 1 else None
        timestamp_ms = int(timestamp_ms) if timestamp_ms else None

        # Extract accuracy (meters)
        accuracy = location_array[2] if len(location_array) > 2 else None
        accuracy = int(accuracy) if accuracy else None

        # Extract place info if available (index 4)
        place_info = location_array[4] if len(location_array) > 4 else None
        place_id = None
        place_name = None
        place_address = None

        if isinstance(place_info, list) and len(place_info) > 2:
            place_id = place_info[0]
            place_name = place_info[1]
            place_address = place_info[2]

        # Extract source device ID (index 6)
        source_device_id = location_array[6] if len(location_array) > 6 else None

        # Extract battery info (index 8) - format: [battery_level, battery_state]
        battery_level = None
        if len(location_array) > 8 and isinstance(location_array[8], list):
            battery_info = location_array[8]
            if len(battery_info) > 0 and battery_info[0] is not None:
                try:
                    battery_level = int(battery_info[0])
                except ValueError, TypeError:
                    _LOGGER.debug("Invalid battery value: %s", battery_info[0])
            # Note: battery_info[1] may contain charging state but not confirmed yet

        # Convert timestamp to ISO format
        timestamp_iso = None
        if timestamp_ms:
            try:
                timestamp_iso = dt_util.utc_from_timestamp(
                    timestamp_ms / 1000
                ).isoformat()
            except (ValueError, OSError) as e:
                _LOGGER.debug("Invalid location timestamp %s: %s", timestamp_ms, e)

        result = {
            "latitude": latitude,
            "longitude": longitude,
            "accuracy": accuracy,
            "timestamp": timestamp_ms,
            "timestamp_iso": timestamp_iso,
            "place_id": place_id,
            "place_name": place_name,
            "place_address": place_address,
            "source_device_id": source_device_id,
            "battery_level": battery_level,
        }

        _LOGGER.debug(
            "Location for child %s: (%s, %s) accuracy=%sm, place=%s, device=%s, battery=%s%%",
            account_id,
            latitude,
            longitude,
            accuracy,
            place_name or "unknown",
            source_device_id,
            battery_level,
        )
        return result
