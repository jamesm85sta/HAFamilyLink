import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from custom_components.familylink.const import DOMAIN, LOGGER_NAME

from custom_components.familylink.client.utils import people_url

_LOGGER = logging.getLogger(LOGGER_NAME)

if TYPE_CHECKING:
    from ..client.AppUsageManager import AppUsageManager
    from ..client.family_link_http_client import FamilyLinkHTTPClient
    from ..client.family_manager import FamilyManager


class FocusModeManager:
    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        http_client: FamilyLinkHTTPClient,
        family_manager: FamilyManager,
        app_manager: AppUsageManager,
    ):
        self.hass = hass
        self.config = config
        self._focus_timers = family_manager
        self._focus_timers: dict[str, Any] = {}

        self.family_manager = family_manager
        self.HTTPclient = http_client
        self.app_manager = app_manager

    async def async_get_focus_mode_status(self, account_id: str) -> dict[str, Any]:
        """Check persistent storage to see if Focus Mode is currently active."""

        store = Store(
            self.hass, version=1, key=f"familylink_focusmode_snapshot_{account_id}"
        )
        stored_data = await store.async_load() or {}

        # If there is a snapshot saved, Focus Mode is currently running!
        focus_mode_data = stored_data.get("focus_mode_data") or {}

        return {
            "is_active": bool(focus_mode_data.get("app_snapshot")),
            "parental_lock": focus_mode_data.get("parental_lock", False),
            "end_time": focus_mode_data.get("end_time"),
        }

    def _schedule_focus_timer(self, account_id: str, end_time: datetime) -> None:
        """Schedule Home Assistant to automatically disable Focus Mode."""

        async def _timer_finished(now: datetime) -> None:
            _LOGGER.info("Focus mode timer finished for %s. Restoring apps", account_id)
            # The system acts as a "parent" so it can bypass the lock!
            await self.async_set_focus_mode(
                enable=False, account_id=account_id, is_parent_request=False
            )

        # Cancel any existing timer for this child to avoid duplicates
        if account_id in self._focus_timers:
            self._focus_timers[account_id]()

        # Tell HA to execute _timer_finished at the exact end_time
        self._focus_timers[account_id] = async_track_point_in_time(
            self.hass, _timer_finished, end_time
        )

    async def async_restore_focus_timers(self) -> None:
        """Check persistent storage on boot and resume or expire active Focus Mode timers."""

        try:
            children = await self.family_manager.async_get_all_supervised_children()
            for child in children:
                account_id = child["id"]
                store = Store(
                    self.hass,
                    version=1,
                    key=f"familylink_focusmode_snapshot_{account_id}",
                )
                stored_data = await store.async_load() or {}

                if stored_data.get("focus_mode_data"):
                    end_time_str = stored_data.get("end_time")
                    if end_time_str:
                        end_time = dt_util.parse_datetime(end_time_str)
                        if end_time:
                            if end_time > dt_util.utcnow():
                                _LOGGER.info(
                                    "Resuming Focus Mode timer for %s (ends at %s)",
                                    account_id,
                                    end_time,
                                )
                                self._schedule_focus_timer(account_id, end_time)
                            else:
                                _LOGGER.info(
                                    "Focus Mode timer for %s expired while HA was offline. Restoring apps",
                                    account_id,
                                )
                                await self.async_set_focus_mode(
                                    enable=False,
                                    account_id=account_id,
                                    is_parent_request=False,
                                )
        except Exception as e:
            _LOGGER.error("Failed to restore focus timers: %s", e)

    async def async_set_focus_mode(
        self,
        enable: bool,
        account_id: str | None = None,
        whitelist: list[str] | None = None,
        is_parent_request: bool = False,
        end_time: datetime | None = None,
    ) -> bool:
        """Enable or disable focus mode, saving and restoring states."""
        if not account_id:
            account_id = await self.family_manager.async_get_supervised_child_id()

        # Initialize persistent storage specifically for this child
        store = Store(
            self.hass, version=1, key=f"familylink_focusmode_snapshot_{account_id}"
        )
        # Load the original snapshot from disk
        stored_data = await store.async_load() or {}
        focus_mode_data = stored_data.get("focus_mode_data", {})
        app_snapshot = focus_mode_data.get("app_snapshot", {})

        apps_data = await self.app_manager.async_get_apps_and_usage(account_id)
        all_apps = apps_data.get("apps", [])

        update_list = []
        if enable:
            # if parent request, upgrade existing focus lock to parental lock

            if focus_mode_data.get("app_snapshot", None):
                if (
                    not focus_mode_data.get("parental_lock", False)
                    and is_parent_request
                ):
                    focus_mode_data["parental_lock"] = True
                    await store.async_save(stored_data)
                    return True
                _LOGGER.warning(
                    "Restricted mode is already active - you must disable it before you can enable it again"
                )
                return False
            default_whitelist = [
                "com.android.dialer",
                "com.android.contacts",
                "com.android.mms",
                "com.google.android.apps.messaging",
                "com.android.settings",
                "com.android.deskclock",
                "com.google.android.apps.maps",
                "com.android.emergency",
                "com.android.systemui",
                "com.android.launcher3",
                "com.google.android.gms",
            ]
            saved_whitelist = []
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if (
                    entry.data.get("auth_url") == self.config.get("auth_url")
                    or entry.entry_id
                ):
                    # Merge entry data and options to catch whitelists wherever they live
                    merged_options = {**entry.data, **entry.options}
                    saved_whitelist = merged_options.get(f"whitelist_{account_id}", [])
                    break
            combined_whitelist = (whitelist or []) + (saved_whitelist or [])

            resolved_whitelist = await self.app_manager._async_resolve_app_names(
                account_id, combined_whitelist
            )

            whitelist_set = set(default_whitelist + resolved_whitelist)

            _LOGGER.info(
                "Enabling app-based school mode. Whitelist: %d apps", len(whitelist_set)
            )

            app_snapshot = {}
            # Apply School Mode restrictions
            for app in all_apps:
                package = app.get("packageName", "")
                if not package:
                    continue
                # Take a full snapshot of every app's current supervision settings
                app_snapshot[package] = app.get("supervisionSetting", {})

                is_blocked = app.get("supervisionSetting", {}).get("hidden", False)

                if package in whitelist_set:
                    # Whitelisted apps must be unblocked if currently blocked
                    if is_blocked:
                        update_list.append([[package], []])
                else:
                    if not is_blocked:
                        update_list.append([[package], [1]])

            await store.async_save(
                {
                    "focus_mode_data": {
                        "app_snapshot": app_snapshot,
                        "parental_lock": is_parent_request,
                        "end_time": end_time.isoformat() if end_time else None,
                    }
                }
            )

            if end_time:
                self._schedule_focus_timer(account_id, end_time)

            _LOGGER.info(
                "Saved full state snapshot of %d apps to persistent storage",
                len(app_snapshot),
            )

        else:
            # Restore snapshot
            _LOGGER.info(
                "Disabling restricted app mode: restoring original app restriction states"
            )

            if not app_snapshot:
                _LOGGER.warning("No snapshot found in storage. Unable to proceed.")
                return False

            if focus_mode_data.get("parental_lock", False) and not is_parent_request:
                _LOGGER.warning(
                    "A Child cannot end a focus mode started by a Parent(admin)"
                )
                return False

            # Iterate through installed apps and restore their original state
            for app in all_apps:
                package = app.get("packageName", "")
                if not package or package not in app_snapshot:
                    continue

                saved_setting = app_snapshot[package]
                current_setting = app.get("supervisionSetting", {})

                if saved_setting == current_setting:
                    continue

                # Determine original state from saved supervisionSetting
                was_hidden = saved_setting.get("hidden", False)
                was_unlimited = (
                    saved_setting.get("alwaysAllowedAppInfo", {}).get(
                        "alwaysAllowedState", ""
                    )
                    == "alwaysAllowedStateEnabled"
                )
                was_time_limit = saved_setting.get("usageLimit", {}).get(
                    "enabled", False
                )
                time_limit = saved_setting.get("usageLimit", {}).get(
                    "dailyUsageLimitMins", None
                )
                # Determine original state from saved supervisionSetting
                if was_hidden:
                    update_list.append([[package], [1]])
                elif was_unlimited:
                    update_list.append([[package], None, None, [1]])
                elif was_time_limit:
                    update_list.append([[package], None, [time_limit, 1]])
                else:  # normal unblocked
                    update_list.append([[package], []])

        # apply changes
        if not update_list:
            if not enable:
                await store.async_save({"focus_mode_data": {}})
            _LOGGER.info(
                "App restriction states are already up to date. No changes made"
            )
            return True

        payload = json.dumps([account_id, update_list])
        url = people_url(account_id, "apps:updateRestrictions")

        await self.HTTPclient.async_request("POST", url, data=payload)
        if enable:
            return True
        await store.async_save({"focus_mode_data": {}})  # wipe the restored data
        _LOGGER.info("Successfully ended focus mode: %s", update_list)
        return True
