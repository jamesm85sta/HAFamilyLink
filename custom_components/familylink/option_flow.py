from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult
from homeassistant.config_entries import OptionsFlow

import voluptuous as vol
from typing import Any
import logging

from .const import (
    CONF_AUTH_URL,
    CONF_ENABLE_LOCATION_TRACKING,
    CONF_TIMEOUT,
    CONF_UPDATE_INTERVAL,
    DEFAULT_TIMEOUT,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    INTEGRATION_NAME,
    LOGGER_NAME,
)


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for Family Link with per-child app whitelists."""

    """Initialize options flow instance state."""

    def __init__(self) -> None:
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

        coordinator = self.hass.data[DOMAIN][self.config_entry.entry_id]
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
                        CONF_UPDATE_INTERVAL,
                        default=current_options.get(
                            CONF_UPDATE_INTERVAL,
                            current_data.get(
                                CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                            ),
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=30, max=3600)),
                    vol.Optional(
                        CONF_TIMEOUT,
                        default=current_options.get(
                            CONF_TIMEOUT,
                            current_data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=10, max=120)),
                    vol.Optional(
                        CONF_ENABLE_LOCATION_TRACKING,
                        default=current_options.get(
                            CONF_ENABLE_LOCATION_TRACKING,
                            current_data.get(CONF_ENABLE_LOCATION_TRACKING, False),
                        ),
                    ): bool,
                    vol.Optional(
                        "use_first_names",
                        default=current_options.get(
                            "use_first_names",
                            current_data.get("use_first_names", True),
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
                installed_apps = child.apps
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
                            options=installed_apps
                            if installed_apps
                            else ["No apps discovered yet"],
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )
