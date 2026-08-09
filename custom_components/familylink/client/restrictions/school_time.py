import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.familylink.const import LOGGER_NAME

from ..utils import people_url, validate_id

_LOGGER = logging.getLogger(LOGGER_NAME)


from ..FamilyLinkHTTPClient import FamilyLinkHTTPClient
from ..FamilyManager import FamilyManager
from .slot_resolver import SlotResolver


class SchoolTimeManager:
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

    async def async_enable_school_time(
        self, account_id: str | None = None, rule_id: str | None = None
    ) -> bool:
        """Enable school time for the rest of the current day (issue #111).

        Creates a daily override (action=2) covering now → 23:59 for today's
        weekday, scoped to the school time rule. This is the same mechanism the
        official Family Link web app uses when the "Today" toggle is checked,
        and is what actually locks the child device immediately. The weekly
        policy is left untouched.
        """
        return await self._async_apply_school_time_today(
            enable=True, account_id=account_id, rule_id=rule_id
        )

    async def async_disable_school_time(
        self, account_id: str | None = None, rule_id: str | None = None
    ) -> bool:
        """Disable school time for the rest of the current day (issue #111).

        Removes any existing schooltime override for today, then creates a
        daily override (action=1) covering now → 23:59. This matches the
        behavior of unchecking the "Today" toggle in the official web app and
        guarantees that an active school time slot is actually suspended on
        the child device.
        """
        return await self._async_apply_school_time_today(
            enable=False, account_id=account_id, rule_id=rule_id
        )

    async def _async_apply_school_time_today(
        self,
        enable: bool,
        account_id: str | None = None,
        rule_id: str | None = None,
    ) -> bool:
        """Apply a school time daily override covering now → 23:59.

        Implements the override mechanism reverse-engineered from the official
        Family Link web app (issue #111). The previous implementation only
        toggled the weekly policy via `timeLimit:update`, which has no effect
        on days that lack a weekly slot or when toggling outside a slot — the
        web app always layers a daily override on top, and so do we now.
        """
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        if not rule_id:
            time_limit_data = await self.slot_resolver.async_get_time_limit(account_id)
            rule_id = time_limit_data.get("schooltime_rule_id")
            if not rule_id:
                _LOGGER.error("Could not find school time rule ID for this account")
                return False

        # Google uses ISO weekday numbering (1=Monday … 7=Sunday) in the user's
        # local time, since Family Link schedules are per-day.
        now_local = dt_util.now()
        weekday = now_local.isoweekday()

        school_time_schedule = time_limit_data.get("school_time_schedule") or []

        today_slots = [
            slot
            for slot in school_time_schedule
            if slot.get("day") == weekday and slot.get("state_flag") == 2
        ]
        if today_slots:
            # Find the absolute earliest start time and latest end time for today
            earliest_start = min(
                today_slots, key=lambda s: s["start"][0] * 60 + s["start"][1]
            )["start"]
            latest_end = max(today_slots, key=lambda s: s["end"][0] * 60 + s["end"][1])[
                "end"
            ]

            start = earliest_start
            end = latest_end

            _LOGGER.debug(
                "Found %d active school time slots for weekday %d. Using bounding window: %s-%s",
                len(today_slots),
                weekday,
                start,
                end,
            )
        else:
            # Safe fallback if they trigger it on a weekend or an unscheduled day
            start, end = [now_local.hour, now_local.minute], [23, 59]
            _LOGGER.warning(
                "No active school time schedule found for weekday %d, using default fallback %s-%s",
                weekday,
                start,
                end,
            )

        # When turning OFF, first remove any existing schooltime override
        # for today so we don't stack conflicting overrides on the same day.
        if not enable:
            overrides = await self._async_list_schooltime_overrides_today(
                account_id, rule_id, weekday
            )
            for override_uuid in overrides:
                await self._async_delete_time_limit_override(account_id, override_uuid)

        weekly_state = 2 if enable else 1

        # step 1 toggle the weekly schedule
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
        weekly_url = people_url(account_id, "timeLimit:update")
        _LOGGER.debug("Updating school time weekly policy to state %s", weekly_state)

        await self.HTTPclient.async_request(
            "PUT",
            weekly_url,
            data=weekly_payload,
            params={"$httpMethod": "PUT"},
        )
        # step 2

        # Payload reverse-engineered from the web app capture. The "9" at
        # index 2 is the override type code for schooltime; the trailing
        # [weekday, rule_uuid] distinguishes schooltime overrides from
        # bedtime ones (which use a CAEQxx code string).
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
                        [weekly_state, start, end, None, [weekday, rule_id]],
                    ]
                ],
                [1],
            ]
        )

        url = people_url(account_id, "timeLimitOverrides:batchCreate")
        _LOGGER.debug(
            "Applying school time override action=%s window=%s-%s weekday=%s rule=%s",
            weekly_state,
            start,
            end,
            weekday,
            rule_id,
        )
        await self.HTTPclient.async_request("POST", url, data=payload)
        _LOGGER.info(
            "Successfully %s school time today for account %s (window %02d:%02d-23:59)",
            "enabled" if enable else "disabled",
            account_id,
            start[0],
            start[1],
        )
        return True

    async def _async_list_schooltime_overrides_today(
        self, account_id: str, rule_id: str, weekday: int
    ) -> list[str]:
        """Return UUIDs of existing schooltime overrides for today.

        Reads the time limit endpoint and extracts override entries whose
        payload references the schooltime rule and the current weekday. Used
        before posting a new override to avoid stacking.
        """
        url = people_url(account_id, "timeLimit")
        params = [
            ("capabilities", "TIME_LIMIT_CLIENT_CAPABILITY_SCHOOLTIME"),
            ("timeLimitKey.type", "SUPERVISED_DEVICES"),
        ]
        data = await self.HTTPclient.async_request("GET", url=url, params=params)

        # Unwrapped structure: data[1] holds the payload. Override entries
        # look like:
        # [uuid, ts, 9, "", "", null, null, null, account_id, null, null, null,
        #  [action, [start_h, m], [end_h, m], null, [weekday, rule_uuid]]]
        matches: list[str] = []
        if not isinstance(data, list) or len(data) < 2:
            return matches
        inner = data[1]
        if not isinstance(inner, list):
            return matches

        for element in inner:
            if not isinstance(element, list):
                continue
            for item in element:
                if not isinstance(item, list) or len(item) < 13:
                    continue
                if not isinstance(item[0], str):
                    continue
                payload = item[12]
                if not isinstance(payload, list) or len(payload) < 5:
                    continue
                rule_ref = payload[4]
                if not isinstance(rule_ref, list) or len(rule_ref) < 2:
                    continue
                if rule_ref[0] != weekday or rule_ref[1] != rule_id:
                    continue
                matches.append(item[0])

        if matches:
            _LOGGER.debug(
                "Found %d existing schooltime override(s) for weekday=%s: %s",
                len(matches),
                weekday,
                matches,
            )
        return matches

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
