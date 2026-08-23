"""Diagnostics support for Google Family Link."""

from __future__ import annotations

import dataclasses
import hashlib
from datetime import date, datetime, time
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import FamilyLinkDataUpdateCoordinator

# Keys to redact from the diagnostic output to protect user privacy
TO_REDACT = {
    # Legacy/Raw API Keys
    "userId",
    "name",
    "email",
    "givenName",
    "familyName",
    "displayName",
    "profileImageUrl",
    "url",
    "deviceId",
    "source_device_id",
    "source_device_name",
    # V2 Dataclass Keys
    "child_id",
    "child_name",
    "first_name",
    "family_name",
    "gender",
    "profile_image_url",
    "birthday",
    "id",
    "device_ids",
    # Location Keys
    "latitude",
    "longitude",
    "accuracy",
    "place_name",
    "place_address",
    "address",
    # Config Keys
    "auth_url",
    "cookie_file",
}


def _as_dict(obj: Any) -> Any:
    """Recursively convert dataclasses/time objects to JSON and anonymize keys."""
    if type(obj).__name__ in ("dict_values", "dict_keys"):
        obj = list(obj)

    if dataclasses.is_dataclass(obj):
        obj = {f.name: getattr(obj, f.name) for f in dataclasses.fields(obj)}

    if isinstance(obj, dict):
        new_dict = {}
        for k, v in obj.items():
            # Handle time objects used as keys
            key_str = k.isoformat() if isinstance(k, (datetime, date, time)) else str(k)

            # --- AGGRESSIVE KEY ANONYMIZATION ---
            # 1. Catch 21-digit Google Account IDs
            if key_str.isdigit() and len(key_str) > 15:
                # Create a unique 6-character hash to prevent dictionary key collisions
                short_hash = hashlib.md5(key_str.encode()).hexdigest()[:6]
                key_str = f"**REDACTED_ACCOUNT_{short_hash}**"

            # 2. Catch long alphanumeric device tokens
            # (avoid standard UUIDs with hyphens, and app packages with dots)
            elif len(key_str) > 30 and "-" not in key_str and "." not in key_str:
                short_hash = hashlib.md5(key_str.encode()).hexdigest()[:6]
                key_str = f"**REDACTED_DEVICE_{short_hash}**"

            new_dict[key_str] = _as_dict(v)
        return new_dict

    if isinstance(obj, (list, tuple)):
        return [_as_dict(item) for item in obj]

    if isinstance(obj, (datetime, date, time)):
        return obj.isoformat()

    return obj


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator: FamilyLinkDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]

    data_dict = _as_dict(coordinator.data) if coordinator.data else {}

    return {
        "config_entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "coordinator_data": async_redact_data(data_dict, TO_REDACT),
    }
