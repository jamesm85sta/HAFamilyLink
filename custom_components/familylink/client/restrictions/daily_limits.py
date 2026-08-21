"""Manager for Google Family Link daily time limits and bonus time.

This module provides the `DailyLimitManager` class, which is responsible for
translating Home Assistant service calls into complex Google API payloads. It
handles enabling or disabling standard daily limits, applying "today only"
overrides, updating permanent weekly limit schedules, and managing temporary
bonus time grants.
"""

import json
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from custom_components.familylink.client import (
    base_manager,
)
from custom_components.familylink.client.capabilities import (
    CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
    CAPABILITY_TODAY_ONLY_OVERRIDES,
    CAPABILITY_UNLOCK_FOR,
    requires_capabilities,
)
from custom_components.familylink.client.const import (
    MAX_DAILY_MINUTES,
    OVERRIDE_TYPE_BONUSTIME,
    OVERRIDE_TYPE_DAILYLIMIT,
    OVERRIDE_TYPE_LOCKLATER,
    STATE_OFF,
    STATE_ON,
)
from custom_components.familylink.client.exceptions import NetworkError
from custom_components.familylink.client.models import FamilyLinkTarget
from custom_components.familylink.client.schedule_data_classes import (
    ActiveBonus,
    DailyLimit,
)
from custom_components.familylink.client.utils import (
    people_url,
)

_LOGGER = logging.getLogger(__name__)


class DailyLimitManager(base_manager.BaseManager):
    """Manager class for handling Family Link daily limits and bonus time overrides."""

    async def async_get_daily_limits_schedule(
        self, account_id: str
    ) -> list[DailyLimit]:
        """
        Retrieves the full list of DailyLimit objects for the week.
        """
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.daily_limits_schedule:
            return []

        return time_limits.daily_limits_schedule

    async def async_get_applied_daily_limit_for_today(
        self, account_id: str, g_device_id: str
    ) -> DailyLimit | None:
        """
        Retrieves today's active daily limit directly from the device's
        applied limits payload.
        """
        applied_data = await self.time_data.get_applied_limits(account_id)
        if not applied_data or not applied_data.devices:
            return None

        # 1. Isolate the target device data
        device = applied_data.devices[g_device_id]
        if not device or not device.daily_limits:
            return None

        # 2. Filter for today's ISO weekday (1-7)
        now_local = datetime.now(ZoneInfo(self.timezone))
        today = now_local.isoweekday()
        today_limits = [limit for limit in device.daily_limits if limit.day == today]
        if not today_limits:
            return None
        today_limits.sort(
            key=lambda x: getattr(x, "last_modified", None) or 0, reverse=True
        )

        return today_limits[0]

    async def async_toggle_daily_limits_schedule(
        self, targets: list[FamilyLinkTarget], enable: bool
    ):
        if enable is None:
            raise ValueError(
                "must provide a value for an enable value async_toggle_school_time"
            )
        _LOGGER.error("!!! TRACER BULLET 2: THE NEW SWITCH CODE IS RUNNING !!!")

        async def _action(account_id: str):
            toggle = STATE_ON if enable else STATE_OFF
            url = people_url(account_id, "timeLimit:update")
            # fmt: off
            payload = json.dumps([None,"105419771194439796076",
                       [None,[[toggle,None,None,None]]]
                       ,None,[1]])
            # fmt: on
            _LOGGER.error("!!! TRACER BULLET3: THE NEW SWITCH CODE IS RUNNING !!!")
            _LOGGER.error(type(self.http_client))
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            targets,
            "Successfully enabled daily limits for children: %s",
            _action,
            self.time_data.clear_cache,
        )

    @requires_capabilities(CAPABILITY_TODAY_ONLY_OVERRIDES)
    async def async_set_today_daily_limit_override(
        self,
        targets: list[FamilyLinkTarget],
        enabled: bool,
        minutes: int = 0,
    ) -> bool:
        """Create a 'Today Only' override for a specific device's daily limit.

        targets: list of FamilyLinkTargets to apply the action to
        enabeled: enable or disable todays override will remove todays
        schedule if disabelled
        minutes for todays override vale

        Args:

            enabled: True to enforce a limit today, False to grant unlimited time today.
            minutes: The specific daily limit in minutes to enforce if enabled is True.

        Returns:
            True if successful across all targeted devices.
        """
        now_local = datetime.now(ZoneInfo(self.timezone))
        today = now_local.isoweekday()

        if minutes < 0 or minutes > MAX_DAILY_MINUTES:
            raise ValueError(f"invalid minutes supplied: {minutes}")
        if enabled is None:
            raise ValueError("enabeled must be supplied")
        state_flag = STATE_ON if enabled else STATE_OFF

        async def _action(account_id: str, g_device_id: str):
            url = people_url(account_id, "timeLimitOverrides:batchCreate")
            slot_id = await self.get_uuid_for_day(account_id, today)
            if not slot_id:
                _LOGGER.debug(
                    "Could not resolve the daily limit slot UUID for day %s.",
                    today,
                )
            # fmt: off
            payload = json.dumps(
                [None,account_id,
                [[None,None,OVERRIDE_TYPE_DAILYLIMIT,g_device_id,None,None,None,None,None,None,None,
                  [state_flag, minutes, slot_id],]]
                ,[1],]
            )

            _LOGGER.debug(
                "Setting today's daily limit override to %s mins (Enabled: %s) for device %s",
                minutes,enabled,g_device_id,)
            # fmt: on
            await self.http_client.async_request("POST", url, data=payload)

        return await self._async_process_devices(
            targets,
            "Successfully applied daily limit for today: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=CAPABILITY_TODAY_ONLY_OVERRIDES,
        )

    async def async_update_daily_limits_schedule(
        self,
        targets: list[FamilyLinkTarget],
        days: list[int] | None,
        enabled: bool,
        minutes: int | None = None,
    ) -> bool:
        """Update the permanent weekly policy for daily limits.

        Args:
            targets: list of FamilyLinkTargets to apply the action to
                a list of IDs, or the keyword 'all' to apply to all supervised children.
            days: A list of ISO weekdays (1=Monday, 7=Sunday) to apply the rule to.
            enabled: True to enforce a limit on these days, False to disable limits.
            minutes: The daily limit in minutes to assign to the specified days.

        Returns:
            True if successfully updated for all targets.
        """
        if enabled is None:
            raise ValueError(
                "must provide a value for an enable value async_set_weekly_daily_limits"
            )
        if minutes is not None and (minutes < 0 or minutes > MAX_DAILY_MINUTES):
            raise ValueError(f"invalid minutes supplied: {minutes}")

        state_flag = STATE_ON if enabled else STATE_OFF
        if not days:
            days = list(range(1, 8))

        if any(day not in range(1, 8) for day in days):
            raise ValueError("All days must be from 1: Monday to 7:Sunday")

        async def _action(account_id: str):
            url = people_url(account_id, "timeLimit:update")
            # Build the payload arrays
            state_updates = []
            time_updates = []

            for day in days:
                slot_id = await self.get_uuid_for_day(account_id, day)
                if not slot_id:
                    continue
                state_updates.append([slot_id, state_flag])
                if minutes is not None:
                    time_updates.append([slot_id, minutes])
            if not state_updates:
                _LOGGER.warning(
                    "No daily limit slots found for account %s on days %s",
                    account_id,
                    days,
                )
                return
            # Payload format requires time_updates to be appended ONLY if it contains data
            rule_updates = [2, None, state_updates]
            if time_updates:
                rule_updates.append(time_updates)
            payload = json.dumps([None, account_id, [None, [rule_updates]], None, [1]])
            _LOGGER.debug(
                "Updating weekly daily limits for %s days %s to %s mins (Enabled: %s)",
                account_id,
                days,
                minutes,
                enabled,
            )
            await self.http_client.async_request(
                "POST", url, data=payload, params={"$httpMethod": "PUT"}
            )

        return await self._async_process_accounts(
            targets,
            "Successfully set new weekly limit data for: %s",
            _action,
            self.time_data.clear_cache,
        )

    async def _async_execute_bonus_set(
        self, account_id: str, g_device_id: str, total_bonus_minutes: int
    ) -> None:
        """Internal helper: Executes a Type 10 Bonus request and invalidates cache."""
        if total_bonus_minutes < 0 or total_bonus_minutes > MAX_DAILY_MINUTES:
            raise ValueError(f"invalid minutes supplied: {total_bonus_minutes}")

        bonus_seconds = total_bonus_minutes * 60
        capabilities = await self.app_data.async_get_device_capabilities(
            child_id=account_id, device_id=g_device_id
        )
        if CAPABILITY_UNLOCK_FOR in capabilities:
            # fmt: off
            payload = json.dumps(
                [None,account_id,
                [[None,None,OVERRIDE_TYPE_BONUSTIME,g_device_id,
                None,None,None,None,None,None,None,None,None,
                [[str(bonus_seconds), 0]],]],[1],]
            )
            # fmt: on
        else:
            # fmt: off
            payload = json.dumps(
                [None,account_id,
                 [[None,None,OVERRIDE_TYPE_LOCKLATER,g_device_id,
                   None,None,None,None,None,None,
                   [str(bonus_seconds*1000)]]],[1]]
            )
            # fmt: on
        url = people_url(account_id, "timeLimitOverrides:batchCreate")
        await self.http_client.async_request("POST", url, data=payload)

    @requires_capabilities(
        CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
        CAPABILITY_UNLOCK_FOR,
        match_any=True,
    )
    async def async_set_time_bonus(
        self, targets: list[FamilyLinkTarget], total_bonus_minutes: int = 30
    ) -> bool:
        """Set an absolute amount of bonus time for a device.

        This replaces any existing bonus time on the device entirely. To match Google's
        safety behavior, it generates the new bonus first, then deletes the old one
        to prevent accidental device locking during the transition.

        Args:
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.
            total_bonus_minutes: Total minutes to grant.

        Returns:
            True if successfully set.
        """

        async def _action(account_id: str, g_device_id: str):
            # Grab existing data
            old_override_id = None
            bonus_data = await self.async_get_active_bonus(account_id, g_device_id)
            old_override_id = None
            if bonus_data and bonus_data.is_active:
                old_override_id = bonus_data.override_id
            await self._async_execute_bonus_set(
                account_id, g_device_id, total_bonus_minutes
            )
            await self._async_delete_override(account_id, old_override_id)

        return await self._async_process_devices(
            targets,
            "Successfully applied bonus time to: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=[
                CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
                CAPABILITY_UNLOCK_FOR,
            ],
            match_any=True,
        )

    @requires_capabilities(
        CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
        CAPABILITY_UNLOCK_FOR,
        match_any=True,
    )
    async def async_adjust_time_bonus(
        self,
        targets: list[FamilyLinkTarget],
        additional_minutes: int,
    ) -> bool:
        """Add additional bonus time incrementally to an existing active bonus.

        Reads the current live countdown, calculates the new total, applies the
        new combined block, and cleans up the old UUID.

        Args:
            additional_minutes: Number of extra minutes to add.
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.
        Returns:
            True if successfully added.
        """

        async def _action(account_id: str, g_device_id: str):
            # Grab existing data
            bonus_data = await self.async_get_active_bonus(account_id, g_device_id)
            current_bonus_mins = 0
            old_override_id = None
            if bonus_data and bonus_data.is_active:
                old_override_id = bonus_data.override_id
                if bonus_data.remaining_time:
                    current_bonus_mins = bonus_data.remaining_time[0]

            new_total_minutes = current_bonus_mins + additional_minutes
            new_total_minutes = max(
                0, min(new_total_minutes, MAX_DAILY_MINUTES)
            )  # clamp new total
            await self._async_execute_bonus_set(
                account_id, g_device_id, new_total_minutes
            )
            await self._async_delete_override(account_id, old_override_id)

        return await self._async_process_devices(
            targets,
            "Successfully applied new bonus: %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=[
                CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
                CAPABILITY_UNLOCK_FOR,
            ],
            match_any=True,
        )

    @requires_capabilities(
        CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
        CAPABILITY_UNLOCK_FOR,
        match_any=True,
    )
    async def async_cancel_time_bonus(self, targets: list[FamilyLinkTarget]) -> bool:
        """Cancel and revoke any active bonus time for the specified devices.

        Args:
            device_ids: A Home Assistant device ID, list of IDs, or 'all'.

        Returns:
            True if all deletions succeeded (or if no active bonuses existed).
        """

        async def _action(account_id: str, g_device_id: str):
            bonus_data = await self.async_get_active_bonus(account_id, g_device_id)
            if not bonus_data or not bonus_data.override_id:
                _LOGGER.debug(
                    "No active bonus override found for device %s", g_device_id
                )
                return

            # Use POST with $httpMethod=DELETE query parameter (Google API convention)
            # TODO: can this be handelled by params? need to test
            await self._async_delete_override(account_id, bonus_data.override_id)

        return await self._async_process_devices(
            targets,
            "Successfully cancelled time bonus for %s",
            _action,
            self.time_data.clear_cache,
            required_capabilities=[
                CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
                CAPABILITY_UNLOCK_FOR,
            ],
            match_any=True,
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

    async def get_uuid_for_day(self, account_id: str, target_day: int) -> str | None:
        """
        Retrieves the UUID object for a specific account and day (1-7).
        """
        # 1. Fetch the cleanly parsed schedule data via the parser/cache
        time_limits = await self.time_data.get_schedule(account_id)

        if not time_limits or not time_limits.daily_limits_schedule:
            return None

        # 2. Find the match using a simple generator expression
        match = next(
            (
                limit
                for limit in time_limits.daily_limits_schedule
                if limit.day == target_day
            ),
            None,
        )
        return match.id if match else None

    async def async_get_active_bonus(
        self, account_id: str, device_id: str
    ) -> ActiveBonus | None:
        """Locate the most recent active bonus time grant for a device from the cache.

        Filters the clean `TimeLimitData.overrides` to isolate the latest Type 10
        override for the given device ID. Calculates the remaining time based on the
        origin timestamp and system time.
        """
        time_data = await self.time_data.get_schedule(account_id)
        if not time_data or not time_data.overrides:
            return None
        BONUS_TYPES = (OVERRIDE_TYPE_BONUSTIME, OVERRIDE_TYPE_LOCKLATER)
        # 1. Hunt for the most recent Type 10 (Bonus Time) override for this device
        most_recent = None
        highest_epoch = -1

        for override in time_data.overrides:
            if (
                override.override_type in BONUS_TYPES
                and override.device_id == device_id
                and override.applied_epoch_ms > highest_epoch
            ):
                highest_epoch = override.applied_epoch_ms
                most_recent = override

        if not most_recent:
            return None

        # 2. Extract timestamps and duration
        applied_epoch_sec = most_recent.applied_epoch_ms / 1000.0
        bonus_seconds = float(most_recent.duration or 0)

        # 3. Calculate expiration and active state
        now = time.time()
        expiration_epoch_sec = applied_epoch_sec + bonus_seconds
        is_active = now < expiration_epoch_sec

        # 4. Compute remaining time tuple [mins, seconds] if active, else None
        if is_active:
            remaining_sec = expiration_epoch_sec - now
            mins = int(remaining_sec // 60)
            secs = int(remaining_sec % 60)
            remaining_time = [mins, secs]
        else:
            remaining_time = None

        return ActiveBonus(
            override_id=most_recent.override_id,
            timestamp_ms=most_recent.applied_epoch_ms,
            bonus_seconds=bonus_seconds,
            remaining_time=remaining_time,
            is_active=is_active,
        )
