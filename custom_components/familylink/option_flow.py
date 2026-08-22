import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import OptionsFlow
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_ENABLE_LOCATION_TRACKING,
    DOMAIN,
    INTEGRATION_NAME,
    LOGGER_NAME,
)


class OptionsFlowHandler(config_entries.OptionsFlow):
    def __init__(self, config_entry: config_entries.ConfigEntry | None = None) -> None:
        super().__init__()
        self._options: dict[str, Any] = {}
        self._selected_child_id: str | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 1: Choose what you want to configure."""
        if not self._options:
            # Load existing options or fallback to entry data
            self._options = dict(self.config_entry.options or self.config_entry.data)

        domain_data = self.hass.data.get(DOMAIN, {})
        coordinator = domain_data.get(self.config_entry.entry_id)

        if not coordinator:
            return self.async_abort(reason="integration_not_running")
        children = coordinator.data.family.children

        # Build dynamic target choices
        options_map = {"general": "General Integration Settings"}
        for child in children.values():
            options_map[f"child_{child.id}"] = f"{child.name} Options"

        if user_input is not None:
            target = user_input.get("config_target")
            if target == "general":
                return await self.async_step_general_settings()
            elif target and target.startswith("child_"):
                self._selected_child_id = target.replace("child_", "", 1)
                return await self.async_step_child_apps()

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("config_target", default="general"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {"value": k, "label": v} for k, v in options_map.items()
                            ],
                            mode=SelectSelectorMode.LIST,
                            multiple=False,
                        )
                    )
                }
            ),
        )

    async def async_step_general_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            # Update the config entry with new options
            self._options.update(user_input)
            return self.async_create_entry(title="", data=self._options)

        # Get current values from config entry data (options first, then data)
        current_options = self.config_entry.options
        current_data = self.config_entry.data

        return self.async_show_form(
            step_id="general_settings",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_ENABLE_LOCATION_TRACKING,
                        default=current_options.get(
                            CONF_ENABLE_LOCATION_TRACKING,
                            current_data.get(CONF_ENABLE_LOCATION_TRACKING, False),
                        ),
                    ): bool,
                    vol.Optional(
                        "enable_admin_protections",
                        default=current_options.get(
                            "enable_admin_protections",
                            current_data.get("enable_admin_protections", True),
                        ),
                    ): bool,
                }
            ),
        )

    async def async_step_child_apps(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2B: Configure per-child app whitelist using tick boxes."""
        coordinator = self.hass.data[DOMAIN][self.config_entry.entry_id]

        # Locate the specific child and their installed apps
        child_name = "Child"
        installed_apps = []
        for child in coordinator.data.family.children.values():
            if child.id == self._selected_child_id:
                child_name = child.name
                # Extract app titles fetched by coordinator
                installed_apps = [
                    {"value": app.package_name, "label": app.short_name}
                    for app in sorted(
                        child.apps.values(), key=lambda a: a.short_name.lower()
                    )
                ]
                break

        if user_input is not None:
            # Save selections uniquely per child in options
            allowed = user_input.get("white_list_apps", [])
            self._options[f"whitelist_{self._selected_child_id}"] = allowed
            return self.async_create_entry(title="", data=self._options)

        current_whitelist = self._options.get(
            f"whitelist_{self._selected_child_id}", []
        )

        return self.async_show_form(
            step_id="child_apps",
            description_placeholders={"child_name": child_name},
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        "white_list_apps",
                        default=current_whitelist,
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=installed_apps,
                            multiple=True,
                        )
                    ),
                }
            ),
        )
