import json
import logging

from homeassistant.core import HomeAssistant

from custom_components.familylink.client import base_manager
from custom_components.familylink.client.family_link_http_client import (
    FamilyLinkHTTPClient,
)
from custom_components.familylink.client.family_manager import FamilyManager
from custom_components.familylink.client.time_data_parser import TimeDataParser
from custom_components.familylink.const import LOGGER_NAME

from ..utils import people_url

_LOGGER = logging.getLogger(LOGGER_NAME)


class SchoolTimeManager(base_manager.BaseManager):
    async def async_toggle_school_time(
        self, device_ids: str | list[str], enable: bool
    ) -> bool:

        if enable is None:
            _LOGGER.error(
                "must provide a value for an enable value async_toggle_school_time"
            )
            return False

        async def _action(account_id: str):
            time_limit_data = await self.time_data.get_schedule(account_id)
            rule_id = time_limit_data.schooltime_rule_id
            if not rule_id:
                _LOGGER.error("Could not find school time rule ID for this account")
                return False
            toggle = 2 if enable else 1
            url = people_url(account_id, "timeLimit:update")
            # fmt: off
            payload = [
                None,
                account_id,
                [[None, None, None, None],
                    None,None,None,[None, [[rule_id, toggle]]],],
                None,[1],]
            # fmt: on
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully enabled daily limit for devices: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def async_toggle_school_today_override(
        self,
        device_ids: str | list[str],
        enable: bool,
        start: list[int] | tuple[int, int] | None,
        end: list[int] | tuple[int, int] | None,
    ) -> bool:
        if not enable:
            start_hour, start_min, end_hour, end_min = 9, 0, 17, 0

        else:
            if start is None or end is None:
                _LOGGER.error(
                    "async_toggle_school_today_override: start and end times are required to enable"
                )
                return False
            if not isinstance(start, (list, tuple)) or not isinstance(
                end, (list, tuple)
            ):
                _LOGGER.error(
                    "async_toggle_school_today_override: start and end times must be a list or tuple [hour, min]"
                )
                return False
            if len(start) != 2 or len(end) != 2:
                _LOGGER.error(
                    "async_toggle_school_today_override: start and end times must contain exactly 2 elements [hour, min]"
                )
                return False
            try:
                start_hour, start_min = int(start[0]), int(start[1])
                end_hour, end_min = int(end[0]), int(end[1])
            except (ValueError, TypeError):
                _LOGGER.error(
                    "async_toggle_school_today_override: Cannot interpret the hours and mins provided as integers"
                )
                return False

        # TODO: should dete before setting a new value!
        async def _action(account_id: str):
            time_limit_data = await self.time_data.get_schedule()
            rule_id = time_limit_data.schooltime_rule_id
            if not rule_id:
                _LOGGER.error("Could not find school time rule ID for this account")
                return False
            url = people_url(account_id, "timeLimit:update")
            toggle = 1
            if enable:
                toggle = 2
            # fmt: off
            payload = json.dumps(
                [None,account_id,[
                [None,None,9,None,None,None,None,None,None,None,None,None,
                [toggle,[start_hour, start_min],[end_hour, end_min],None,
                    [3, rule_id],],]],[1],]
            )
            # fmt: on
            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_accounts(
            device_ids,
            "Successfully enabled school time override for today: %s",
            _action,
            post_action=self.time_data.clear_cache,
        )

    async def _async_delete_time_limit_override(
        self, account_id: str, override_uuid: str
    ) -> bool:
        """Delete a single timeLimitOverride by UUID."""
        url = people_url(account_id, f"timeLimitOverride/{override_uuid}")

        await self.http_client.async_request(
            "POST", url, params={"$httpMethod": "DELETE"}
        )
        _LOGGER.debug("Deleted school time override %s", override_uuid)
        return True
