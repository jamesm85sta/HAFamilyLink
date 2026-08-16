"""Manager for Google Family Link School Time constraints.

This module provides the SchoolTimeManager class to translate Home Assistant
service calls into Google API payloads for configuring weekly school time
restrictions, managing complex schedules with breaks, and applying
temporary 'today only' overrides.
"""

from custom_components.familylink.client.capabilities import (
    CAPABILITY_SCHOOL_TIME_MODE,
    CAPABILITY_TODAY_ONLY_OVERRIDES,
    requires_capabilities,
)

import asyncio
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from custom_components.familylink.client import base_manager
from custom_components.familylink.client.const import (
    DEFAULT_SCHOOL_END,
    DEFAULT_SCHOOL_START,
    OVERRIDE_TYPE_SCHEDULE,
    STATE_OFF,
    STATE_ON,
)
from custom_components.familylink.client.exceptions import NetworkError
from custom_components.familylink.client.models import FamilyLinkTarget
from custom_components.familylink.client.schedule_data_classes import TimeWindow
from custom_components.familylink.client.utils import people_url

_LOGGER = logging.getLogger(__name__)


class SchoolTimeManager(base_manager.BaseManager):
    """Manager class for handling Family Link school time schedules and overrides."""

    async def async_get_school_time_schedule(self, account_id: str) -> list[TimeWindow]:
        """
        Retrieves the full list of shooltime objects for the week.
        """
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.school_time_schedule:
            return []

        return time_limits.school_time_schedule

    async def async_get_applied_school_time_for_today(
        self, account_id: str
    ) -> list[TimeWindow] | None:
        """
        Retrieves today's active school schedule directly from the device's
        applied limits payload.
        """
        applied_data = await self.time_data.get_applied_limits(account_id)
        schedule_data = await self.time_data.get_schedule(account_id)
        if not schedule_data or not schedule_data.schooltime_rule_id:
            return None
        rule_id = schedule_data.schooltime_rule_id
        # 2. Filter for today's ISO weekday (1-7)
        now_local = datetime.now(ZoneInfo(self.timezone))
        today = now_local.isoweekday()
        if not applied_data or not applied_data.devices:
            return None
        current_school_times = []
        for device in applied_data.devices.values():
            if not device or not device.time_windows:
                continue
            for time_window in device.time_windows:
                if (
                    time_window.enabled
                    and time_window.day == today
                    and time_window.parent_rule_id == rule_id
                    and time_window not in current_school_times
                ):
                    current_school_times.append(time_window)
        _LOGGER.debug(
            "Temporary testing in async_get_applied_school_time_for_today %s",
            current_school_times,
        )

        return current_school_times if current_school_times else None

    @requires_capabilities(CAPABILITY_SCHOOL_TIME_MODE)
    async def async_toggle_school_time_weekly_schedule(
        self, targets: list[FamilyLinkTarget], enable: bool, apply_today: bool = True
    ) -> bool:
        """Toggle the weekly school time schedule on or off.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
            enable: True to enable the school time schedule, False to disable it.
            apply_today: If True, also immediately applies this state to today's active override.

        Returns:
            True if successful across all targeted accounts.

        Raises:
            ValueError: If the `enable` state is not provided.
        """
        if enable is None:
            raise ValueError(
                "must provide a value for an enable value async_toggle_school_time"
            )
        if apply_today:
            success = await self.async_update_school_time_override(targets, enable)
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
            targets,
            "Successfully enabled school_time for devices: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=CAPABILITY_SCHOOL_TIME_MODE,
        )

    @requires_capabilities(CAPABILITY_SCHOOL_TIME_MODE)
    async def async_update_school_time_schedule(
        self,
        targets: list[FamilyLinkTarget],
        days: list[int],
        enabled: bool,
        start: tuple[int, int] | None = None,
        end: tuple[int, int] | None = None,
        break_start: tuple[int, int] | None = None,
        break_end: tuple[int, int] | None = None,
        apply_today: bool = True,
    ):
        """Update the permanent weekly schedule for school time.

        Configures the specific start and end times for school time, optionally including
        a single break period, for the specified days of the week.

        Args:
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.
            days: A list of ISO weekdays (1=Monday, 7=Sunday) to apply the rule to.
                Defaults to [1, 2, 3, 4, 5] (Monday-Friday) if not provided.
            enabled: True to enforce school time on these days, False to disable.
            start: A tuple of (hours, minutes) representing the start of the school day.
            end: A tuple of (hours, minutes) representing the end of the school day.
            break_start: An optional tuple of (hours, minutes) for the start of a break.
            break_end: An optional tuple of (hours, minutes) for the end of a break.
            apply_today: If True, applies the new times as an immediate override for today.

        Returns:
            True if successfully updated for all targeted accounts.

        Raises:
            ValueError: If input times are invalid, out of bounds (0-23, 0-59), or if
                the break interval does not fall completely within the start/end window.
        """
        toggle = STATE_ON if enabled else STATE_OFF
        if not days:
            days = list(range(1, 6))
        if (break_start and not break_end) or (break_end and not break_start):
            raise ValueError(
                "both break start and end times must be provided or neither."
            )
        if start and not (0 <= start[0] <= 23 and 0 <= start[1] <= 59):
            raise ValueError("Invalid start time.")
        if end and not (0 <= end[0] <= 23 and 0 <= end[1] <= 59):
            raise ValueError("Invalid end time.")
        if break_start and not (
            0 <= break_start[0] <= 23 and 0 <= break_start[1] <= 59
        ):
            raise ValueError("Invalid break_start time.")
        if break_end and not (0 <= break_end[0] <= 23 and 0 <= break_end[1] <= 59):
            raise ValueError("Invalid break_end time.")
        if start and end and start == end:
            raise ValueError("school_time start and end times cannot be identical.")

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
            raise ValueError("break time must be contained within the school day.")
        if any(day not in range(1, 8) for day in days):
            raise ValueError("All days must be from 1: Monday to 7:Sunday")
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
            if not schedule or not schedule.schooltime_rule_id:
                _LOGGER.error(
                    "Could not find schooltime_rule_id for account %s", account_id
                )
                return False
            rule_id = schedule.schooltime_rule_id

            for day in days:
                slot_ids = await self._get_uuid_for_day(account_id, day) or []

                if not enabled:
                    for slot in slot_ids:
                        state_updates.append([slot, toggle])
                else:
                    if not intervals:
                        for slot in slot_ids:
                            state_updates.append([slot, toggle])
                    else:
                        # 1. Handle Deletions (If we have 2 existing slots, but only want 1)
                        while len(slot_ids) > len(intervals):
                            deleted_uuids.append(slot_ids.pop())

                        # 2. Map the existing slots to the requested intervals
                        for i, slot_id in enumerate(slot_ids):
                            time_updates.append(
                                [slot_id, list(intervals[i][0]), list(intervals[i][1])]
                            )
                            state_updates.append([slot_id, toggle])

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

        success = await self._async_process_accounts(
            targets,
            "Successfully set new school times for: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=CAPABILITY_SCHOOL_TIME_MODE,
        )

        if apply_today:
            await asyncio.sleep(0.1)
            success = success and await self.async_update_school_time_override(
                targets, enabled, start, end
            )

        return success

    @requires_capabilities(CAPABILITY_SCHOOL_TIME_MODE, CAPABILITY_TODAY_ONLY_OVERRIDES)
    async def async_update_school_time_override(
        self,
        targets: list[FamilyLinkTarget],
        enable: bool,
        start: tuple[int, int] | None = None,
        end: tuple[int, int] | None = None,
    ) -> bool:
        """Create a 'Today Only' override for the school time schedule.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
            enable: True to enforce a school time override today, False to disable.
            start: An optional tuple of (hours, minutes) representing the start time.
                Defaults to the weekly schedule's start time, or 8:30 if none exists.
            end: An optional tuple of (hours, minutes) representing the end time.
                Defaults to the weekly schedule's end time, or 16:00 if none exists.

        Returns:
            True if successful across all targeted accounts.

        Raises:
            ValueError: If input times are invalid, out of bounds, or if the enable state is missing.
        """
        if start and not (0 <= start[0] <= 23 and 0 <= start[1] <= 59):
            raise ValueError("Invalid start time.")
        if end and not (0 <= end[0] <= 23 and 0 <= end[1] <= 59):
            raise ValueError("Invalid end time.")
        if enable is None:
            raise ValueError(
                "must provide a value for an enable value async_update_school_time_override"
            )

        async def _action(account_id: str):
            toggle = STATE_ON if enable else STATE_OFF
            # Pick the weekly bedtime slot matching today;
            now_local = datetime.now(ZoneInfo(self.timezone))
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
            if schedule_data.school_time_schedule:
                for entry in schedule_data.school_time_schedule:
                    if entry.day == today:
                        if def_start is None or entry.start < def_start:
                            def_start = entry.start
                        if def_end is None or entry.end > def_end:
                            def_end = entry.end

            resolved_start = (
                start if start is not None else (def_start or DEFAULT_SCHOOL_START)
            )
            resolved_end = end if end is not None else (def_end or DEFAULT_SCHOOL_END)

            override_id = await self._async_get_override_id(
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
            targets,
            "Successfully applied school time override for today: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=[
                CAPABILITY_SCHOOL_TIME_MODE,
                CAPABILITY_TODAY_ONLY_OVERRIDES,
            ],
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
