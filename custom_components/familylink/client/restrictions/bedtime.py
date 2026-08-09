import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.schedules import (
    parse_time_string,
)

from ..utils import people_url, is_bedtime_slot_row

_LOGGER = logging.getLogger(LOGGER_NAME)
from ..FamilyLinkHTTPClient import FamilyLinkHTTPClient
from ..FamilyManager import FamilyManager
from .slot_resolver import SlotResolver


class BedtimeManager:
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
        self.slot_resolver = SlotResolver(self.HTTPclient, self.family_manager)

    async def async_enable_bedtime(
        self, account_id: str | None = None, rule_id: str | None = None
    ) -> bool:
        """Enable bedtime, mirroring the Family Link web app (issue #113).

        Posts both calls the web app sends when the user toggles bedtime on
        and confirms "Apply changes to today as well?":

        1. `PUT timeLimit:update` flips the weekly revision to state 2.
        2. `POST timeLimitOverrides:batchCreate` posts a per-day override
           (action=2) with today's weekly bedtime hours, so the change takes
           effect on the child device for tonight without waiting for the
           weekly slot to start fresh.

        Without step 2 the child device may not see the change until the
        next weekly slot — that's exactly what issue #113 reported.
        """
        return await self._async_apply_bedtime_today(
            enable=True, account_id=account_id, rule_id=rule_id
        )

    async def async_disable_bedtime(
        self, account_id: str | None = None, rule_id: str | None = None
    ) -> bool:
        """Disable bedtime, mirroring the Family Link web app (issue #113).

        Posts both calls the web app sends when the user toggles bedtime
        off and confirms "Apply changes to today as well?":

        1. `PUT timeLimit:update` flips the weekly revision to state 1.
        2. `POST timeLimitOverrides:batchCreate` posts a per-day override
           (action=1) so the bedtime slot already running tonight is
           actually suspended on the child device.
        """
        return await self._async_apply_bedtime_today(
            enable=False, account_id=account_id, rule_id=rule_id
        )

    async def _async_apply_bedtime_today(
        self,
        enable: bool,
        account_id: str | None = None,
        rule_id: str | None = None,
    ) -> bool:
        """Flip the weekly bedtime policy AND post a per-day override.

        This combination is what the Family Link web app sends when the user
        toggles the bedtime weekly switch and confirms "Apply changes to
        today as well?". Doing only the weekly PUT (the previous behavior)
        left the child device unaffected on days where the weekly schedule
        and tonight's actual hours diverged — issue #113.
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        # Need the rule_id (always) AND today's bedtime hours (for the
        # override payload). Fetch both via one call to async_get_time_limit.
        time_limit_data = await self.slot_resolver.async_get_time_limit(account_id)
        if not rule_id:
            rule_id = time_limit_data.get("bedtime_rule_id")
            if not rule_id:
                _LOGGER.error("Could not find bedtime rule ID for this account")
                return False

        # Pick the weekly bedtime slot matching today;
        now_local = dt_util.now()
        weekday = now_local.isoweekday()
        day_code = await self._async_get_weekly_bedtime_slot_id(account_id, weekday)
        if not day_code:
            _LOGGER.error(
                "Unexpected weekday %s — cannot build bedtime override", weekday
            )
            return False

        bedtime_schedule = time_limit_data.get("bedtime_schedule") or []
        _LOGGER.debug(
            "Bedtime schedule has %d entries (looking for weekday %d): %s",
            len(bedtime_schedule),
            weekday,
            bedtime_schedule,
        )

        start, end = [21, 30], [7, 0]
        for slot in bedtime_schedule:
            if slot.get("day") == weekday:
                slot_start = slot.get("start")
                slot_end = slot.get("end")
                if isinstance(slot_start, list) and len(slot_start) == 2:
                    start = slot_start
                if isinstance(slot_end, list) and len(slot_end) == 2:
                    end = slot_end
                _LOGGER.debug(
                    "Using schedule slot for weekday %d: %s-%s", weekday, start, end
                )
                break
        else:
            _LOGGER.warning(
                "No bedtime schedule found for weekday %d, using default %s-%s",
                weekday,
                start,
                end,
            )

        # Step 1: flip the weekly policy. The web app sends this even
        # when the user only wants "tonight" because the dialog choice
        # also persists the weekly state.
        weekly_state = 2 if enable else 1
        weekly_payload = json.dumps(
            [
                None,
                account_id,
                [
                    [None, None, None, None],
                    None,
                    None,
                    None,
                    [None, [[rule_id, weekly_state]]],
                ],
                None,
                [1],
            ]
        )
        _LOGGER.info("Override payload: %s", weekly_payload)

        weekly_url = people_url(account_id, "timeLimit:update")
        await self.HTTPclient.async_request(
            "PUT",
            weekly_url,
            data=weekly_payload,
            params={"$httpMethod": "PUT"},
        )

        # Step 2: post the per-day override.
        action = 2 if enable else 1
        override_payload = json.dumps(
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
                        [action, start, end, day_code],
                    ]
                ],
                [1],
            ]
        )
        _LOGGER.info("Override payload: %s", override_payload)
        override_url = people_url(account_id, "timeLimitOverrides:batchCreate")
        _LOGGER.debug(
            "Applying bedtime override action=%s window=%s-%s day_code=%s rule=%s",
            action,
            start,
            end,
            day_code,
            rule_id,
        )
        await self.HTTPclient.async_request("POST", override_url, data=override_payload)
        _LOGGER.info(
            "Successfully %s bedtime for account %s (weekly + tonight %02d:%02d-%02d:%02d)",
            "enabled" if enable else "disabled",
            account_id,
            start[0],
            start[1],
            end[0],
            end[1],
        )
        return True

    async def _async_get_weekly_bedtime_slot_id(
        self, account_id: str, day: int
    ) -> str | None:
        """Fetch the live weekly schedule and resolve the slot id for `day`."""
        data = await self.slot_resolver._get_weekly_slot_cache(account_id)
        if not data:
            return None

        def _search(node: Any) -> str | None:
            if isinstance(node, list):
                if is_bedtime_slot_row(node, day):
                    return node[0]
                for item in node:
                    found = _search(item)
                    if found:
                        return found
            elif isinstance(node, dict):
                for item in node.values():
                    found = _search(item)
                    if found:
                        return found
            return None

        return _search(data)

    async def async_set_bedtime(
        self,
        start_time: str,
        end_time: str,
        day: int | None = None,
        account_id: str | None = None,
        scope: str = "weekly",
    ) -> bool:
        """Set bedtime (downtime) hours for a given day.

        Args:
                start_time: Bedtime start time in HH:MM format (e.g., "20:45")
                end_time: Bedtime end time in HH:MM format (e.g., "07:30")
                day: Day of week (1=Monday, 7=Sunday). Defaults to today if not specified.
                account_id: User ID of the supervised child (optional)
                scope: "weekly" (default) edits the RECURRING weekly schedule slot for
                `day` — this is what the Family Link web app's "Programmation de la
                semaine" does and what users expect from "set bedtime" (issue #129).
                "today" posts a one-off per-day override ("Ce soir seulement") that
                does NOT change the recurring schedule.

        Returns:
                True if successful, False otherwise

        Notes:
                The two scopes hit different Google endpoints:
                  - weekly -> POST people/{id}/timeLimit:update?$httpMethod=PUT
                body [None, id, [[None,None,None,[["CAEQxx",[sh,sm],[eh,em]]]],
                  None,None,None,[]], None, [1]]
                Only the modified day is sent; Google MERGES it into the existing
                weekly schedule (other days are untouched), confirmed on-device.
                  - today  -> POST people/{id}/timeLimitOverrides:batchCreate
                a type-9 override [.,.,9,...,[2,[sh,sm],[eh,em],"CAEQxx"]].
                See GOOGLE_FAMILY_LINK_API_ANALYSIS.md.
        """

        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        scope = (scope or "weekly").lower()
        if scope not in ("weekly", "today"):
            _LOGGER.error(
                "Invalid bedtime scope %r (expected 'weekly' or 'today')", scope
            )
            return False

        # Get the familylink
        try:
            # Parse start and end times. parse_time_string also range-checks the
            # hours/minutes, which the old inline int() split did not: "99:99"
            # used to reach Google and be rejected there.
            start_hour, start_min = parse_time_string(start_time)
            end_hour, end_min = parse_time_string(end_time)

            # Use provided day or default to today
            if day is None:
                day = dt_util.now().isoweekday()

            if day not in range(1, 8):
                raise ValueError("Invalid day: %s. Must be 1-7 (Monday-Sunday)" % day)
            day_code = await self._async_get_weekly_bedtime_slot_id(account_id, day)
            if not day_code:
                _LOGGER.error(
                    "Cannot set bedtime: No dynamic slot ID found for day %s",
                    day,
                )
                return False

            if scope == "weekly":
                # Edit the recurring weekly schedule slot for this day. Sending a
                # single day merges into the existing schedule server-side (other
                # days keep their hours). This is the payload the web app sends
                # when a day is edited in "Programmation de la semaine".
                payload = json.dumps(
                    [
                        None,
                        account_id,
                        [
                            [
                                None,
                                None,
                                None,
                                [
                                    [
                                        day_code,
                                        [start_hour, start_min],
                                        [end_hour, end_min],
                                    ]
                                ],
                            ],
                            None,
                            None,
                            None,
                            [],
                        ],
                        None,
                        [1],
                    ]
                )
                url = people_url(account_id, "timeLimit:update")
                _LOGGER.debug(
                    "Setting WEEKLY bedtime %s-%s for day=%s (code=%s)",
                    start_time,
                    end_time,
                    day,
                    day_code,
                )
                await self.HTTPclient.async_request(
                    "POST", url, data=payload, params={"$httpMethod": "PUT"}
                )
                return True

            # scope == "today": one-off per-day override ("Ce soir seulement").
            # Type 9 = bedtime override, action 2 = enabled.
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
                            [2, [start_hour, start_min], [end_hour, end_min], day_code],
                        ]
                    ],
                    [1],
                ]
            )
            url = people_url(account_id, "timeLimitOverrides:batchCreate")
            _LOGGER.debug(
                "Setting TODAY-only bedtime %s-%s for day=%s (code=%s)",
                start_time,
                end_time,
                day,
                day_code,
            )
            await self.HTTPclient.async_request("POST", url, data=payload)
            _LOGGER.info(
                "Successfully set today-only bedtime %s-%s for day %s",
                start_time,
                end_time,
                day,
            )
            return True

        except ValueError as err:
            _LOGGER.error("Invalid time format: %s", err)
            return False
