"""Manager for Google Family Link Bedtime constraints.

This module provides the BedtimeManager class to translate Home Assistant
service calls into Google API payloads for configuring weekly bedtime
restrictions and applying temporary 'today only' overrides.
"""

import json
import logging
from datetime import datetime, time
from zoneinfo import ZoneInfo

from custom_components.familylink.client import (
    base_manager,
)
from custom_components.familylink.client.capabilities import (
    CAPABILITY_BEDTIME,
    CAPABILITY_TODAY_ONLY_OVERRIDES,
    requires_capabilities,
)
from custom_components.familylink.client.const import (
    DEFAULT_BEDTIME_END,
    DEFAULT_BEDTIME_START,
    OVERRIDE_TYPE_SCHEDULE,
    STATE_OFF,
    STATE_ON,
)
from custom_components.familylink.client.models import FamilyLinkTarget
from custom_components.familylink.client.schedule_data_classes import TimeWindow
from custom_components.familylink.client.utils import people_url

_LOGGER = logging.getLogger(__name__)


class BedtimeManager(base_manager.BaseManager):
    """Manager class for handling Family Link bedtime schedules and overrides."""

    async def async_get_bedtime_schedule(self, account_id: str) -> list[TimeWindow]:
        """
        Retrieves the full list of bedtime objects for the week.
        """
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.bedtime_schedule:
            return []

        return time_limits.bedtime_schedule

    async def async_get_applied_bedtime_for_today(
        self, account_id: str, g_device_id: str
    ) -> TimeWindow | None:
        """
        Retrieves today's active bedtime limit directly from the device's
        applied limits payload.
        """
        applied_data = await self.time_data.get_applied_limits(account_id)
        if not applied_data or not applied_data.devices:
            return None
        schedule_data = await self.time_data.get_schedule(account_id)
        if not schedule_data or not schedule_data.bedtime_rule_id:
            return None
        device = applied_data.devices[g_device_id]
        if not device or not device.time_windows:
            return None
        now_local = datetime.now(ZoneInfo(self.timezone))
        today = now_local.isoweekday()
        rule_id = schedule_data.bedtime_rule_id
        today_entry = [
            entry
            for entry in device.time_windows
            if entry.day == today and entry.parent_rule_id == rule_id
        ]
        # 2. Filter for today's ISO weekday (1-7)
        if not today_entry:
            return None
        today_entry.sort(
            key=lambda x: getattr(x, "last_modified", None) or 0, reverse=True
        )
        return today_entry[0]

    @requires_capabilities(CAPABILITY_BEDTIME)
    async def async_toggle_bedtime_weekly_schedule(
        self, targets: list[FamilyLinkTarget], enable: bool, apply_today: bool = True
    ) -> bool:
        """Toggle the weekly bedtime schedule on or off.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
            enable: True to enable the bedtime schedule, False to disable it.
            apply_today: If True, also immediately applies this state to today's active override.

        Returns:
            True if successful across all targeted accounts.

        Raises:
            ValueError: If the `enable` state is not provided.
        """
        if enable is None:
            raise ValueError(
                "must provide a value for an enable value async_toggle_bedtime_weekly_schedule"
            )
        if apply_today:
            success = await self.async_update_bedtime_override(targets, enable)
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
                raise ValueError("CRITICAL: Missing school time rule ID!")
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
                method="POST", url=url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            targets,
            "Successfully enabled/disabled the weekly bedtime schedule: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=CAPABILITY_BEDTIME,
        )

    @requires_capabilities(CAPABILITY_BEDTIME)
    async def async_update_bedtime_schedule(
        self,
        targets: list[FamilyLinkTarget],
        days: list[int] | None,
        enabled: bool,
        start: time | None = None,
        end: time | None = None,
        apply_today: bool = True,
    ):
        """Update the permanent weekly schedule for bedtime.

        Configures the specific start and end times for bedtime for the specified days
        of the week.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
            days: A list of ISO weekdays (1=Monday, 7=Sunday) to apply the rule to.
                Defaults to all 7 days if not provided.
            enabled: True to enforce bedtime on these days, False to disable.
            start: An optional tuple of (hours, minutes) representing the bedtime start.
            end: An optional tuple of (hours, minutes) representing the bedtime end (wake up time).
            apply_today: If True, applies the new times as an immediate override for today.

        Returns:
            True if successfully updated for all targeted accounts.

        Raises:
            ValueError: If input times are invalid, out of bounds (0-23, 0-59), if
                start and end times are identical, or if invalid days are provided.
        """
        toggle = STATE_ON if enabled else STATE_OFF
        if not days:
            days = list(range(1, 8))
        if start and not (0 <= start[0] <= 23 and 0 <= start[1] <= 59):
            raise ValueError("Invalid start time.")
        if end and not (0 <= end[0] <= 23 and 0 <= end[1] <= 59):
            raise ValueError("Invalid end time.")

        if start and end and start == end:
            raise ValueError("Bedtime start and end times cannot be identical.")
        if start and end and start < end:
            start, end = end, start
        if any(day not in range(1, 8) for day in days):
            raise ValueError("All days must be from 1: Monday to 7:Sunday")

        async def _action(account_id: str):
            slot_toggles = []
            slot_times = None
            url = people_url(account_id, "timeLimit:update")
            for day in days:
                slot_id = await self.get_uuid_for_day(account_id, day)
                if not slot_id:
                    continue
                slot_toggles.append([slot_id, toggle])

                if enabled and start and end:
                    if slot_times is None:
                        slot_times = []
                    slot_times.append(
                        [slot_id, [start.hour, start.minute], [end.hour, end.minute]]
                    )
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
            targets,
            "Successfully set new bedtime limit for: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=CAPABILITY_BEDTIME,
        )

        now_local = datetime.now(ZoneInfo(self.timezone))
        today = now_local.isoweekday()
        if apply_today and today in days:
            success = success and await self.async_update_bedtime_override(
                targets, enabled, start, end
            )
        return success

    @requires_capabilities(CAPABILITY_BEDTIME, CAPABILITY_TODAY_ONLY_OVERRIDES)
    async def async_update_bedtime_override(
        self,
        targets: list[FamilyLinkTarget],
        enable: bool,
        start: time | None = None,
        end: time | None = None,
    ) -> bool:
        """Create a 'Today Only' override for the bedtime schedule.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
            enable: True to enforce a bedtime override today, False to disable.
            start: An optional tuple of (hours, minutes) representing the start time.
                Defaults to the weekly schedule's start time, or 21:00 if none exists.
            end: An optional tuple of (hours, minutes) representing the end time.
                Defaults to the weekly schedule's end time, or 7:00 if none exists.

        Returns:
            True if successful across all targeted accounts.

        Raises:
            ValueError: If input times are invalid, out of bounds, or if the enable
            state is missing.
        """
        if enable is None:
            raise ValueError(
                "must provide a value for an enable value async_toggle_bedtime_override"
            )
        if start and not (0 <= start[0] <= 23 and 0 <= start[1] <= 59):
            raise ValueError("Invalid start time.")
        if end and not (0 <= end[0] <= 23 and 0 <= end[1] <= 59):
            raise ValueError("Invalid end time.")
        if start and end and start == end:
            raise ValueError("Bedtime start and end times cannot be identical.")
        if start and end and start < end:
            start, end = end, start

        async def _action(account_id: str):

            toggle = STATE_ON if enable else STATE_OFF
            # Pick the weekly bedtime slot matching today;
            now_local = datetime.now(ZoneInfo(self.timezone))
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

            resolved_start = (
                start if start is not None else (def_start or DEFAULT_BEDTIME_START)
            )
            resolved_end = end if end is not None else (def_end or DEFAULT_BEDTIME_END)

            if not day_code:
                _LOGGER.error(
                    "Could not resolve the bedtime slot UUID for day %s", today
                )
                return False
            url = people_url(account_id, "timeLimitOverrides:batchCreate")
            # fmt: off
            payload = json.dumps(
            [None,account_id,
             [[None,None,OVERRIDE_TYPE_SCHEDULE,None,None,None,None,None,None,None,None,None,
               [toggle, [resolved_start.hour, resolved_start.minute], [resolved_end.hour, resolved_end.minute], day_code]]],[1]]
            )
            # fmt: on
            _LOGGER.debug(
                "Setting today's bedtime override to %s - %s (Enabled: %s) for device %s",
                resolved_start,
                resolved_end,
                enable,
                account_id,
            )

            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_accounts(
            targets,
            "Successfully applied bedtime override for today: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=[CAPABILITY_BEDTIME, CAPABILITY_TODAY_ONLY_OVERRIDES],
            match_any=False,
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
