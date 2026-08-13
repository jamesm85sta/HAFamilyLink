import json
import logging

from homeassistant.util import dt as dt_util

from custom_components.familylink.client import (
    base_manager,
)
from custom_components.familylink.const import LOGGER_NAME

from ..const import OVERRIDE_TYPE_SCHEDULE, STATE_OFF, STATE_ON
from ..schedule_data_classes import TimeWindow
from ..utils import people_url

_LOGGER = logging.getLogger(LOGGER_NAME)


class BedtimeManager(base_manager.BaseManager):
    async def async_get_bedtime_schedule(self, account_id: str) -> list[TimeWindow]:
        """
        Retrieves the full list of DailyLimit objects for the week.
        """
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.bedtime_schedule:
            return []

        return time_limits.bedtime_schedule

    async def async_get_applied_bedtime_for_today(
        self, account_id: str
    ) -> TimeWindow | None:
        """
        Retrieves today's active daily limit directly from the device's
        applied limits payload.
        """
        applied_data = await self.time_data.get_applied_limits(account_id)
        schedule_data = await self.time_data.get_schedule(account_id)
        if not schedule_data or not schedule_data.bedtime_rule_id:
            return None
        rule_id = schedule_data.bedtime_rule_id
        # 2. Filter for today's ISO weekday (1-7)
        today = dt_util.now().isoweekday()
        if not applied_data or not applied_data.devices:
            return None
        current_bedtimes = []
        for device in applied_data.devices:
            if not device or not device.time_windows:
                continue
            for time_window in device.time_windows:
                if (
                    time_window.enabled
                    and time_window.day == today
                    and time_window.parent_rule_id == rule_id
                ):
                    if time_window not in current_bedtimes:
                        current_bedtimes.append(time_window)
        _LOGGER.debug(
            "Temporary testing in async_get_applied_daily_limit_for_today %s",
            current_bedtimes,
        )

        return current_bedtimes[0] if current_bedtimes else None

    async def async_toggle_bedtime_weekly_schedule(
        self, device_ids: str | list[str], enable: bool, apply_today: bool = True
    ) -> bool:
        if enable is None:
            _LOGGER.error(
                "must provide a value for an enable value async_toggle_bedtime_weekly_schedule"
            )
            return False
        if apply_today:
            success = await self.async_update_bedtime_override(device_ids, enable)
            if not success:
                return success

        async def _action(account_id: str):
            toggle = STATE_ON if enable else STATE_OFF
            time_limit_data = await self.time_data.get_schedule(account_id)
            if not time_limit_data:
                _LOGGER.debug(
                    "async_toggle_bedtime_weekly_schedule: unable to fetch schedule for account %s",
                    account_id,
                )
                return False
            rule_id = time_limit_data.bedtime_rule_id
            if rule_id is None:
                _LOGGER.debug(
                    "async_toggle_bedtime_weekly_schedule: unable to get rule id"
                )
                return False
            url = people_url(account_id, "timeLimit:update")
            # fmt: off

            payload = json.dumps(
                [None,account_id,
                [[None,None,None,None],None,None,None,
                [None,[[rule_id,toggle]]]]
                ,None,[toggle]]
            )
            # fmt: on
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully enabled/disabled the weekly bedtime schedule: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def async_update_bedtime_schedule(
        self,
        device_ids: str | list[str],
        days: list[int] | None,
        enabled: bool,
        start: tuple[int, int] | None = None,
        end: tuple[int, int] | None = None,
        apply_today: bool = True,
    ):
        toggle = STATE_ON if enabled else STATE_OFF
        if not days:
            days = list(range(1, 8))
        if start and end and start == end:
            _LOGGER.error("Bedtime start and end times cannot be identical.")
            return False
        if start and end and start[0] < end[0]:
            start, end = end, start

        async def _action(account_id: str):
            slot_toggles = []
            slot_times = None
            url = people_url(account_id, "timeLimit:update")
            for day in days:
                if day not in range(1, 8):
                    _LOGGER.error("Invalid day: %s given", day)
                    continue
                slot_id = await self.get_uuid_for_day(account_id, day)
                if not slot_id:
                    continue
                slot_toggles.append([slot_id, toggle])

                if enabled and start and end:
                    if slot_times is None:
                        slot_times = []
                    slot_times.append([slot_id, list(start), list(end)])
            if not slot_toggles and not slot_times:
                _LOGGER.error(
                    "No valid bedtime slots found to update for account %s", account_id
                )
                return False

            payload = json.dumps(
                [
                    None,
                    account_id,
                    [[None, None, slot_toggles, slot_times], None, None, None, []],
                    None,
                    [1],
                ]
            )
            # fmt: on
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        success = await self._async_process_accounts(
            device_ids,
            "Successfully set new bedtime limit for: %s",
            _action,
            self.time_data.clear_cache,
        )

        now_local = dt_util.now()
        today = now_local.isoweekday()
        if apply_today and today in days:
            success = success and await self.async_update_bedtime_override(
                device_ids, enabled, start, end
            )
        return success

    async def async_update_bedtime_override(
        self,
        device_ids: str | list[str],
        enable: bool,
        start: tuple[int, int] | None = None,
        end: tuple[int, int] | None = None,
    ) -> bool:
        if enable is None:
            _LOGGER.error(
                "must provide a value for an enable value async_toggle_bedtime_override"
            )
            return False

        async def _action(account_id: str):

            toggle = STATE_ON if enable else STATE_OFF
            # Pick the weekly bedtime slot matching today;
            now_local = dt_util.now()
            today = now_local.isoweekday()

            # try to load the regular weekly schedule if no override
            time_limit_data = await self.time_data.get_schedule(account_id)
            def_start, def_end, day_code = None, None, None
            if not time_limit_data or not time_limit_data.bedtime_schedule:
                _LOGGER.error(
                    "Could not fetch bedtime schedule for account %s", account_id
                )
                return False
            for entry in time_limit_data.bedtime_schedule:
                if entry.day == today:
                    def_start = entry.start
                    def_end = entry.end
                    day_code = entry.slot_id
                    break

            resolved_start = start if start is not None else (def_start or (21, 0))
            resolved_end = end if end is not None else (def_end or (7, 0))

            if not day_code:
                _LOGGER.error(
                    "Could not resolve the daily limit slot UUID for day %s", today
                )
                return False
            url = people_url(account_id, "timeLimitOverrides:batchCreate")
            # fmt: off
            payload = json.dumps(
            [None,account_id,
             [[None,None,OVERRIDE_TYPE_SCHEDULE,None,None,None,None,None,None,None,None,None,
               [toggle,list(resolved_start),list(resolved_end),day_code]]],[1]]
            )
            # fmt: on
            _LOGGER.debug(
                "Setting today's daily bedtime override to %s - %s (Enabled: %s) for device %s",
                resolved_start,
                resolved_end,
                enable,
                account_id,
            )

            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_accounts(
            device_ids,
            "Successfully applied bedtime override for today: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def get_uuid_for_day(self, account_id: str, target_day: int) -> str | None:
        """
        Retrieves the UUID object for a specific account and day (1-7).
        """
        # 1. Fetch the cleanly parsed schedule data via the parser/cache
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.bedtime_schedule:
            return None

        # 2. Find the match using a simple generator expression
        match = next(
            (
                limit
                for limit in time_limits.bedtime_schedule
                if limit.day == target_day
            ),
            None,
        )
        return match.slot_id if match else None
