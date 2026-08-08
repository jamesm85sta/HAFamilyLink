from homeassistant.exceptions import ServiceValidationError
import logging
from ..const import LOGGER_NAME, DOMAIN
from homeassistant.core import ServiceCall
from homeassistant.helpers import device_registry as dr

_LOGGER = logging.getLogger(LOGGER_NAME)

# throws a validation error is the current entity isn't being used be an admin


async def _verify_admin(entity) -> None:
    """Verify the user pressing the switch is an Admin."""
    options = {
        **entity.coordinator.entry.data,
        **entity.coordinator.entry.options,
    }
    if not options.get("enable_admin_protections", False):
        return

    # If triggered by a user in the UI, check their permissions
    if entity._context and entity._context.user_id:
        user = await entity.hass.auth.async_get_user(entity._context.user_id)
        if user and not user.is_admin:
            raise ServiceValidationError(
                "Permission Denied: Only parents can use the Master Switch!"
            )


async def _verify_admin_service(call: ServiceCall) -> None:
    """Verify the user calling a service is an Admin based on the target device's config entry."""
    hass = call.hass

    # Extract device_id from the service call data (adjust key if your service uses a different name like 'device_ids')
    device_id = call.data.get("entity_id")

    target_entry = None

    if device_id:
        # Fetch Home Assistant's Device Registry
        device_registry = dr.async_get(hass)
        device_entry = device_registry.async_get(device_id)

        if device_entry:
            # Find which config entry ID belongs to our integration domain
            for entry_id in device_entry.config_entries:
                entry = hass.config_entries.async_get_entry(entry_id)
                if entry and entry.domain == DOMAIN:
                    target_entry = entry
                    break

    # Fallback if no device_id was passed or found (e.g., domain-wide service call)
    if not target_entry:
        entries = hass.config_entries.async_entries(DOMAIN)
        if len(entries) == 1:
            target_entry = entries[0]  # Safe if there's only one hub/child configured

    # If we still can't determine a target entry, or admin protections aren't enabled for it, skip the check
    if target_entry:
        options = {**target_entry.data, **target_entry.options}
        if not options.get("enable_admin_protections", False):
            return
    else:
        # If multiple entries exist and we can't map the device, default to safe behavior or skip
        return

    # Check user permissions from the service call context
    if call.context and call.context.user_id:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user and not user.is_admin:
            raise ServiceValidationError(
                "Permission Denied: Only parents can execute this service!"
            )
