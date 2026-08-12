import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.familylink.const import LOGGER_NAME

from ..utils import people_url, validate_id

_LOGGER = logging.getLogger(LOGGER_NAME)
from custom_components.familylink.client.restrictions import slot_resolver
from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.exceptions import NetworkError
from custom_components.familylink.client import base_manager

from ..family_link_http_client import FamilyLinkHTTPClient
from ..family_manager import FamilyManager
from .slot_resolver import SlotResolver


class SchoolTimeManager(base_manager.BaseManager):
    def __init__(
        self,
        hass: HomeAssistant,
        http_client: FamilyLinkHTTPClient,
        family_mng: FamilyManager,
        slot_res: slot_resolver.SlotResolver,
    ):

        super().__init__(hass, http_client, family_mng)
        self.slot_res = slot_res

    async def async_toggle_school_time(
        self, device_ids: str | list[str], enable: bool
    ) -> bool:
        """docstring"""
        if enable is None:
            _LOGGER.error(
                "must provide a value for an enable value async_toggle_school_time"
            )
            return False

        async def _action(account_id: str):
            time_limit_data = await self.slot_res.async_get_time_limit(account_id)
            rule_id = time_limit_data.get("schooltime_rule_id")
            if not rule_id:
                _LOGGER.error("Could not find school time rule ID for this account")
                return False
            toggle = 2 if enable else 1
            url = people_url(account_id, "timeLimit:update")
            payload = [
                None,
                account_id,
                [
                    [None, None, None, None],
                    None,
                    None,
                    None,
                    [None, [[rule_id, toggle]]],
                ],
                None,
                [1],
            ]
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully enabled daily limit for devices: %s",
            _action,
            self.slot_res.clear_cache,
        )

    async def async_toggle_school_today_override(
        self,
        device_ids: str | list[str],
        enable: bool,
        start: list[int] | tuple[int, int] | None,
        end: list[int] | tuple[int, int] | None,
    ) -> bool:
        """"""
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

        async def _action(account_id: str):
            time_limit_data = await self.slot_res.async_get_time_limit(account_id)
            rule_id = time_limit_data.get("schooltime_rule_id")
            if not rule_id:
                _LOGGER.error("Could not find school time rule ID for this account")
                return False
            url = people_url(account_id, "timeLimit:update")
            toggle = 1
            if enable:
                toggle = 2
            payload = json.dumps(
                [
                    None,
                    account_id,
                    [
                        [
                            None,
                            None,
                            9,
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            [
                                toggle,
                                [start_hour, start_min],
                                [end_hour, end_min],
                                None,
                                [3, rule_id],
                            ],
                        ]
                    ],
                    [1],
                ]
            )
            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_accounts(
            device_ids,
            "Successfully enabled school time override for today: %s",
            _action,
            post_action=self.slot_res.clear_cache,
        )

    # async def _async_list_schooltime_overrides_today(
    #     self, account_id: str, rule_id: str, weekday: int
    # ) -> list[str]:
    #     """Return UUIDs of existing schooltime overrides for today.

    #     Reads the time limit endpoint and extracts override entries whose
    #     payload references the schooltime rule and the current weekday. Used
    #     before posting a new override to avoid stacking.
    #     """
    #     url = people_url(account_id, "timeLimit")
    #     params = [
    #         ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
    #         ("timeLimitKey.type", "SUPERVISED_DEVICES"),
    #     ]
    #     data = await self.HTTPclient.async_request("GET", url=url, params=params)

    #     # Unwrapped structure: data[1] holds the payload. Override entries
    #     # look like:
    #     # [uuid, ts, 9, "", "", null, null, null, account_id, null, null, null,
    #     #  [action, [start_h, m], [end_h, m], null, [weekday, rule_uuid]]]
    #     matches: list[str] = []
    #     if not isinstance(data, list) or len(data) < 2:
    #         return matches
    #     inner = data[1]
    #     if not isinstance(inner, list):
    #         return matches

    #     for element in inner:
    #         if not isinstance(element, list):
    #             continue
    #         for item in element:
    #             if not isinstance(item, list) or len(item) < 13:
    #                 continue
    #             if not isinstance(item[0], str):
    #                 continue
    #             payload = item[12]
    #             if not isinstance(payload, list) or len(payload) < 5:
    #                 continue
    #             rule_ref = payload[4]
    #             if not isinstance(rule_ref, list) or len(rule_ref) < 2:
    #                 continue
    #             if rule_ref[0] != weekday or rule_ref[1] != rule_id:
    #                 continue
    #             matches.append(item[0])

    #     if matches:
    #         _LOGGER.debug(
    #             "Found %d existing schooltime override(s) for weekday=%s: %s",
    #             len(matches),
    #             weekday,
    #             matches,
    #         )
    #     return matches

    # async def _async_delete_time_limit_override(
    #     self, account_id: str, override_uuid: str
    # ) -> bool:
    #     """Delete a single timeLimitOverride by UUID."""
    #     url = people_url(account_id, f"timeLimitOverride/{override_uuid}")

    #     validate_id(override_uuid, "override_uuid")
    #     await self.HTTPclient.async_request(
    #         "POST", url, params={"$httpMethod": "DELETE"}
    #     )
    #     _LOGGER.debug("Deleted school time override %s", override_uuid)
    #     return True
