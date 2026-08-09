import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.schedules import (
    DAY_CODES,
)

from ..utils import people_url, validate_id

_LOGGER = logging.getLogger(LOGGER_NAME)

if TYPE_CHECKING:
    from ..FamilyLinkHTTPClient import FamilyLinkHTTPClient
    from ..FamilyManager import FamilyManager


class DailyLimitManager:
    # Day-of-week → day_code used by Google's batchCreate payloads (bedtime
    # overrides, daily limit overrides). ISO weekday: 1=Monday … 7=Sunday.
    # Defined in schedules.py; aliased here so the existing self._DAY_CODES
    # call sites keep working without a second copy of the table.
    _DAY_CODES = DAY_CODES

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        http_client: FamilyLinkHTTPClient,
        family_manager: FamilyManager,
    ):
        self.hass = hass
        self.config = config
        self._focus_timers = family_manager
        self._focus_timers: dict[str, Any] = {}

        self.family_manager = family_manager
        self.HTTPclient = http_client

    async def _async_delete_time_limit_override(
        self, account_id: str, override_uuid: str
    ) -> bool:
        """Delete a single timeLimitOverride by UUID."""
        url = people_url(account_id, f"timeLimitOverride/{override_uuid}")

        validate_id(override_uuid, "override_uuid")
        await self.HTTPclient.async_request(
            "POST", url, params={"$httpMethod": "DELETE"}
        )
        _LOGGER.debug("Deleted school time override %s", override_uuid)
        return True

    async def async_enable_daily_limit(self, account_id: str | None = None) -> bool:
        """Enable daily time limit for a child.

        Args:
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "timeLimit:update")

        # Payload format: [null, account_id, [null, [[2, null, null, null]]], null, [1]]
        # Status 2 = enabled
        payload = json.dumps(
            [None, account_id, [None, [[2, None, None, None]]], None, [1]]
        )
        _LOGGER.debug("Enabling daily limit for account %s", account_id)
        await self.HTTPclient.async_request(
            "PUT", url, data=payload, params={"$httpMethod": "PUT"}
        )
        _LOGGER.info("Successfully enabled daily limit for account %s", account_id)
        return True

    async def async_disable_daily_limit(self, account_id: str | None = None) -> bool:
        """Disable daily time limit for a child.

        Args:
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "timeLimit:update")

        # Payload format: [null, account_id, [null, [[1, null, null, null]]], null, [1]]
        # Status 1 = disabled
        payload = json.dumps(
            [None, account_id, [None, [[1, None, None, None]]], None, [1]]
        )

        _LOGGER.debug("Disabling daily limit for account %s", account_id)

        await self.HTTPclient.async_request(
            "PUT", url, data=payload, params={"$httpMethod": "PUT"}
        )
        _LOGGER.info("Successfully disabled daily limit for account %s", account_id)
        return True

    async def async_set_daily_limit(
        self, daily_minutes: int, device_id: str, account_id: str | None = None
    ) -> bool:
        """Set daily time limit duration for a device.

        Args:
                daily_minutes: Number of minutes allowed per day (e.g., 120 for 2 hours)
                device_id: Device ID (device token)
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()
        url = people_url(account_id, "timeLimitOverrides:batchCreate")

        # Get current day of week (1=Monday, 7=Sunday) and map to CAEQ code
        current_day = dt_util.now().isoweekday()
        day_code = self._DAY_CODES[current_day]

        # Payload format: [null, account_id, [[null, null, 8, device_token, null, null, null, null, null, null, null, [2, daily_minutes, day_code]]], [1]]
        payload = json.dumps(
            [
                None,
                account_id,
                [
                    [
                        None,
                        None,
                        8,
                        device_id,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        [2, daily_minutes, day_code],
                    ]
                ],
                [1],
            ]
        )
        _LOGGER.debug(
            "Setting daily limit to %s minutes for device %s (day=%s, code=%s)",
            daily_minutes,
            device_id,
            current_day,
            day_code,
        )
        await self.HTTPclient.async_request("POST", url, data=payload)
        _LOGGER.info(
            "Successfully set daily limit to %s minutes for device %s",
            daily_minutes,
            device_id,
        )
        return True

    async def async_add_time_bonus(
        self, bonus_minutes: int, device_id: str, account_id: str | None = None
    ) -> bool:
        """Add a time bonus to a device (e.g., 30 minutes extra screen time).

        Args:
                bonus_minutes: Number of minutes to add (e.g., 30 for 30 minutes)
                device_id: Device ID (device token)
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """

        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        # Convert minutes to seconds
        bonus_seconds = bonus_minutes * 60

        # Payload format: [null, account_id, [[null, null, 10, device_token, null, null, null, null, null, null, null, null, null, [[bonus_seconds, 0]]]], [1]]
        payload = json.dumps(
            [
                None,
                account_id,
                [
                    [
                        None,
                        None,
                        10,
                        device_id,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        [[str(bonus_seconds), 0]],
                    ]
                ],
                [1],
            ]
        )
        url = people_url(account_id, "timeLimitOverrides:batchCreate")
        _LOGGER.debug(
            "Adding %s minutes time bonus to device %s",
            bonus_minutes,
            device_id,
        )

        await self.HTTPclient.async_request("POST", url, data=payload)
        _LOGGER.info(
            "Successfully added %s minutes time bonus to device %s",
            bonus_minutes,
            device_id,
        )
        return True

    async def async_cancel_time_bonus(
        self, override_id: str, account_id: str | None = None
    ) -> bool:
        """Cancel an active time bonus override.

        Args:
                override_id: The UUID of the time limit override to cancel
                account_id: User ID of the supervised child (optional)

        Returns:
                True if successful, False otherwise
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        # Use POST with $httpMethod=DELETE query parameter (Google API convention)
        validate_id(override_id, "override_id")
        url = (
            people_url(account_id, f"timeLimitOverride/{override_id}")
            + "?$httpMethod=DELETE"
        )
        _LOGGER.debug(
            "Cancelling time bonus override %s for account %s",
            override_id,
            account_id,
        )

        await self.HTTPclient.async_request("POST", url)
        _LOGGER.info("Successfully cancelled time bonus override %s", override_id)
        return True
