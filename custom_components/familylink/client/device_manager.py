"""Device manager for Google Family Link integration."""

from __future__ import annotations

import json
import logging
from custom_components.familylink.client.models import FamilyLinkTarget

from homeassistant.util import dt as dt_util

from custom_components.familylink.client import (
    base_manager,
)
from custom_components.familylink.client.const import (
    BASE_URL,
    DEVICE_RING_ACTION_CODE,
    LOCATION_REFRESH_MODE_DO_NOT_REFRESH,
    LOCATION_REFRESH_MODE_REFRESH,
    LOCK_STATE_LOCKED,
    LOCK_STATE_UNLOCKED,
)
from custom_components.familylink.client.models import LocationData
from custom_components.familylink.client.utils import people_url
from custom_components.familylink.client.capabilities import (
    CAPABILITY_RING,
    CAPABILITY_ON_DEMAND_LOCK_DEVICE,
    requires_capabilities,
)

_LOGGER = logging.getLogger(__name__)


class DeviceManager(base_manager.BaseManager):
    """Manager class for handling Family Link device controls and location."""

    async def async_get_device_lock_status(
        self, account_id: str, g_device_id: str
    ) -> bool | None:
        """
        Check if a physical device is currently locked based on applied limits/overrides.
        """
        applied_data = await self.time_data.get_applied_limits(account_id)
        if not applied_data or not applied_data.devices:
            return None

        device = applied_data.devices.get(g_device_id)
        if not device:
            return None

        return device.is_locked

    @requires_capabilities(CAPABILITY_ON_DEMAND_LOCK_DEVICE)
    async def async_toggle_device_lock(
        self, device_ids: list[FamilyLinkTarget], lock: bool
    ) -> bool:
        """Control a Family Link device (lock/unlock).

        Args:
            device_ids: HA device ID, list of IDs, or 'all'.
            action: "lock" or "unlock".

        Returns:
            True if successful, False otherwise.
        """
        if lock is None:
            raise ValueError(
                "Error in lock_device: you must provide a lock state- True or false."
            )
        toggle = LOCK_STATE_UNLOCKED
        action = "unlock"
        if lock:
            toggle = LOCK_STATE_LOCKED
            action = "lock"

        async def _action(account_id: str, g_device_id: str):
            url = people_url(account_id, "timeLimitOverrides:batchCreate")
            payload = json.dumps(
                [None, account_id, [[None, None, toggle, g_device_id]], [1]]
            )
            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_devices(
            device_ids,
            f"Successfully {action}ed devices: %s",
            _action,
            required_capabilities=CAPABILITY_ON_DEMAND_LOCK_DEVICE,
        )

    @requires_capabilities(CAPABILITY_RING)
    async def async_ring_device(self, device_ids: list[FamilyLinkTarget]) -> bool:
        """Ring a Family Link device (make it sound to help locate it).

        Args:
            device_ids: HA device ID, list of IDs, or 'all'.

        Returns:
            True if the ring command was accepted, False otherwise.
        """

        async def _action(account_id: str, g_device_id: str):
            url = people_url(account_id, f"devices/{g_device_id}:executeRemoteAction")
            payload = json.dumps(
                [
                    None,
                    account_id,
                    g_device_id,
                    [DEVICE_RING_ACTION_CODE, None, g_device_id, 0],
                ]
            )
            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_devices(
            device_ids,
            "Successfully rang devices: %s",
            _action,
            required_capabilities=CAPABILITY_RING,
        )

    async def async_get_location(
        self, account_id: str, refresh: bool = False
    ) -> LocationData | None:
        """Get location data for a supervised child.

        Args:
            account_id: User ID of the supervised child.
            refresh: If True, request fresh location from device (uses more battery).
                     If False, return cached location from Google servers.

        Returns:
            A LocationData dataclass instance or None if not available.
        """

        url = f"{BASE_URL}/families/mine/location/{account_id}"
        params = [
            (
                "locationRefreshMode",
                LOCATION_REFRESH_MODE_REFRESH
                if refresh
                else LOCATION_REFRESH_MODE_DO_NOT_REFRESH,
            ),
            ("supportedConsents", "SUPERVISED_LOCATION_SHARING"),
        ]

        # Note: allow_404 is used because Google sometimes returns 404 if the child's location is entirely off
        data = await self.http_client.async_request(
            "GET", url, params=params, allow_404=True
        )
        _LOGGER.debug(data)

        if not isinstance(data, list) or len(data) < 2:
            return None

        child_data = data[1] if len(data) > 1 else None
        if not isinstance(child_data, list) or len(child_data) < 3:
            return None

        location_array = child_data[2] if len(child_data) > 2 else None
        if not isinstance(location_array, list) or len(location_array) < 2:
            return None

        coords = location_array[0] if len(location_array) > 0 else None
        if not isinstance(coords, list) or len(coords) < 2:
            return None

        latitude = coords[0]
        longitude = coords[1]

        timestamp_ms = location_array[1] if len(location_array) > 1 else None
        timestamp_ms = int(timestamp_ms) if timestamp_ms else None

        accuracy = location_array[2] if len(location_array) > 2 else None
        accuracy = int(accuracy) if accuracy else None

        place_info = location_array[4] if len(location_array) > 4 else None
        place_id, place_name, place_address = None, None, None

        if isinstance(place_info, list) and len(place_info) > 2:
            place_id, place_name, place_address = (
                place_info[0],
                place_info[1],
                place_info[2],
            )

        source_device_id = location_array[6] if len(location_array) > 6 else None

        battery_level = None
        if len(location_array) > 8 and isinstance(location_array[8], list):
            battery_info = location_array[8]
            if len(battery_info) > 0 and battery_info[0] is not None:
                try:
                    battery_level = int(battery_info[0])
                except (ValueError, TypeError):
                    pass

        timestamp_iso = None
        if timestamp_ms:
            try:
                timestamp_iso = dt_util.utc_from_timestamp(
                    timestamp_ms / 1000
                ).isoformat()
            except (ValueError, OSError):
                pass

        return LocationData(
            latitude=latitude,
            longitude=longitude,
            accuracy=accuracy,
            timestamp=timestamp_ms,
            timestamp_iso=timestamp_iso,
            place_id=place_id,
            place_name=place_name,
            place_address=place_address,
            source_device_id=source_device_id,
            battery_level=battery_level,
        )
