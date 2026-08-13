import asyncio
import json
import logging

from homeassistant.util import dt as dt_util

from custom_components.familylink.client import base_manager
from custom_components.familylink.const import LOGGER_NAME

from ..const import OVERRIDE_TYPE_SCHEDULE, STATE_OFF, STATE_ON
from ..utils import people_url

_LOGGER = logging.getLogger(LOGGER_NAME)
from custom_components.familylink.exceptions import NetworkError

from ..schedule_data_classes import TimeWindow


class SchoolTimeManager(base_manager.BaseManager):
    async def async_get_school_time_schedule(self, account_id: str) -> list[TimeWindow]:
        """
        Retrieves the full list of DailyLimit objects for the week.
        """
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.school_time_schedule:
            return []

        return time_limits.school_time_schedule

    async def async_get_applied_school_time_for_today(
        self, account_id: str
    ) -> list[TimeWindow] | None:
        """
        Retrieves today's active daily limit directly from the device's
        applied limits payload.
        """
        applied_data = await self.time_data.get_applied_limits(account_id)
        schedule_data = await self.time_data.get_schedule(account_id)
        if not schedule_data or schedule_data.school_rule_id:
            return None
        rule_id = schedule_data.schooltime_rule_id
        # 2. Filter for today's ISO weekday (1-7)
        today = dt_util.now().isoweekday()
        if not applied_data or not applied_data.devices:
            return None
        current_school_times = []
        for device in applied_data.devices:
            if not device or not device.time_windows:
                continue
            for time_window in device.time_windows:
                if (
                    time_window.enabled
                    and time_window.day == today
                    and time_window.parent_rule_id == rule_id
                ):
                    if time_window not in current_school_times:
                        current_school_times.append(time_window)
        _LOGGER.debug(
            "Temporary testing in async_get_applied_daily_limit_for_today %s",
            current_school_times,
        )

        return current_school_times if current_school_times else None

    async def async_toggle_school_time_weekly_schedule(
        self, device_ids: str | list[str], enable: bool, apply_today: bool = True
    ) -> bool:

        if enable is None:
            _LOGGER.error(
                "must provide a value for an enable value async_toggle_school_time"
            )
            return False
        if apply_today:
            success = await self.async_update_school_time_override(device_ids, enable)
            if not success:
                return success

        async def _action(account_id: str):
            toggle = STATE_ON if enable else STATE_OFF
            time_limit_data = await self.time_data.get_schedule(account_id)
            if not time_limit_data:
                _LOGGER.error(
                    "async_toggle_school_time_weekly_schedule: unable to fetch schedule for account %s",
                    account_id,
                )
                return False
            rule_id = time_limit_data.schooltime_rule_id
            if rule_id is None:
                _LOGGER.debug("Could not find school time rule ID for:%s", account_id)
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
            "Successfully enabled school_time for devices: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def async_update_school_time_schedule(
        self,
        device_ids: str | list[str],
        days: list[int],
        enabled: bool,
        start: tuple[int, int] | None = None,
        end: tuple[int, int] | None = None,
        break_start: tuple[int, int] | None = None,
        break_end: tuple[int, int] | None = None,
        apply_today: bool = True,
    ):
        toggle = STATE_ON if enabled else STATE_OFF
        if not days:
            days = list(range(1, 6))
        if start and end and start == end:
            _LOGGER.error("school_time start and end times cannot be identical.")
            return False
        if start and end and end < start:
            start, end = end, start
        if break_start == break_end:
            break_start, break_end = None, None
        if break_start and break_end and break_end < break_start:
            break_start, break_end = break_end, break_start
        if (
            start
            and end
            and break_start
            and break_end
            and (break_start < start or break_end > end)
        ):
            _LOGGER.error("break time must be contained within the school day.")
            return False
        intervals = []
        if start and end and break_start and break_end:
            intervals = [[start, break_start], [break_end, end]]
        elif start and end:
            intervals = [[start, end]]

        async def _action(account_id: str):
            creations = []
            state_updates = []
            time_updates = []
            deleted_uuids = []

            url = people_url(account_id, "timeLimit:update")

            # Fetch the Parent Rule ID from your cache
            schedule = await self.time_data.get_schedule(account_id)
            if not schedule or not schedule.school_time_rule_id:
                _LOGGER.error(
                    "Could not find school_time_rule_id for account %s", account_id
                )
                return False
            rule_id = schedule.school_time_rule_id

            for day in days:
                if day not in range(1, 8):
                    continue

                slot_ids = await self._get_uuid_for_day(account_id, day) or []

                if not enabled:
                    for slot in slot_ids:
                        state_updates.append([slot, 1])
                else:
                    if not intervals:
                        for slot in slot_ids:
                            state_updates.append([slot, 2])
                    else:
                        # 1. Handle Deletions (If we have 2 existing slots, but only want 1)
                        while len(slot_ids) > len(intervals):
                            deleted_uuids.append(slot_ids.pop())

                        # 2. Map the existing slots to the requested intervals
                        for i, slot_id in enumerate(slot_ids):
                            time_updates.append(
                                [slot_id, list(intervals[i][0]), list(intervals[i][1])]
                            )
                            state_updates.append([slot_id, 2])

                        # 3. Handle Creations (If we want 2 intervals, but only have 1 existing slot)
                        if len(intervals) > len(slot_ids):
                            for i in range(len(slot_ids), len(intervals)):
                                creations.append(
                                    [
                                        None,  # No UUID yet
                                        day,  # Day integer
                                        2,  # State ON
                                        list(intervals[i][0]),  # Start Time
                                        list(intervals[i][1]),  # End Time
                                        None,
                                        None,
                                        rule_id,  # Parent Rule ID
                                    ]
                                )

            if (
                not state_updates
                and not time_updates
                and not creations
                and not deleted_uuids
            ):
                return False

            # Build the payload mapping exactly to your reverse-engineered array
            rule_array = [
                None,
                creations or None,
                state_updates or None,
                time_updates or None,
                None,
                deleted_uuids or None,
            ]

            payload = json.dumps(
                [None, account_id, [rule_array, None, None, None, []], None, [1]]
            )

            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            device_ids,
            "Successfully set new school times for: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def async_update_school_time_override(
        self,
        device_ids: str | list[str],
        enable: bool,
        start: tuple[int, int] | None = None,
        end: tuple[int, int] | None = None,
    ) -> bool:
        if enable is None:
            _LOGGER.error(
                "must provide a value for an enable value async_update_school_time_override"
            )
            return False

        async def _action(account_id: str):
            toggle = STATE_ON if enable else STATE_OFF
            # Pick the weekly bedtime slot matching today;
            now_local = dt_util.now()
            today = now_local.isoweekday()
            schedule_data = await self.time_data.get_schedule(account_id)
            if not schedule_data or not schedule_data.schooltime_rule_id:
                _LOGGER.error(
                    "Could not fetch bedtime schedule for account %s", account_id
                )
                return False
            rule_id = schedule_data.schooltime_rule_id
            # try to load the regular weekly schedule if no override
            def_start, def_end = None, None
            if schedule_data.school_time_schedule_schedule:
                for entry in schedule_data.school_time_schedule:
                    if entry.day == today:
                        if def_start is None or entry.start < def_start:
                            def_start = entry.start
                        if def_end is None or entry.end > def_end:
                            def_end = entry.end

            resolved_start = start if start is not None else (def_start or (8, 30))
            resolved_end = end if end is not None else (def_end or (16, 0))

            override_id = self.async_get_override_id(
                account_id, "", OVERRIDE_TYPE_SCHEDULE
            )

            await self._async_delete_override(account_id, override_id)
            await asyncio.sleep(0.1)
            url = people_url(account_id, "timeLimitOverrides:batchCreate")

            # fmt: off
            payload = json.dumps(
                [None,account_id,
                [[None,None,OVERRIDE_TYPE_SCHEDULE,None,None,None,None,None,None,None,None,None,
                    [toggle,list(resolved_start),list(resolved_end),None,[ today,rule_id]]]]
                ,[1]]
            )
            # fmt: on

            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_accounts(
            device_ids,
            "Successfully applied school time override for today: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def _async_delete_override(self, account_id: str, override_id: str) -> None:
        """Helper to safely delete an obsolete override ID."""
        if not override_id:
            return
        try:
            url = (
                people_url(account_id, f"timeLimitOverride/{override_id}")
                + "?$httpMethod=DELETE"
            )
            await self.http_client.async_request("POST", url)
            _LOGGER.debug("Cleaned up old override %s", override_id)
        except NetworkError as err:
            _LOGGER.warning("Failed to clean up old override %s: %s", override_id, err)

    async def _get_uuid_for_day(
        self, account_id: str, target_day: int
    ) -> list[str] | None:
        """
        Retrieves the UUID object for a specific account and day (1-7).
        """
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.school_time_schedule:
            return None

        uuids = []
        for item in time_limits.school_time_schedule:
            if item.day == target_day and item.slot_id not in uuids:
                uuids.append(item.slot_id)
        return uuids if uuids else None
