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
    if not options.get("enable_admin_protections", True):
        return

    # If triggered by a user in the UI, check their permissions
    if getattr(entity, "_context", None) and entity._context.user_id:
        user = await entity.hass.auth.async_get_user(entity._context.user_id)
        if user and not user.is_admin:
            _LOGGER.debug(
                "Action blocked for unauthorised user %s: %s",
                user.name,
                getattr(entity, "name", "Entity"),
            )
            raise ServiceValidationError(
                "Permission Denied: Only parents can use this control!"
            )


async def _verify_admin_service(call: ServiceCall, coordinator) -> None:
    """Verify the user calling a service is an Admin based on the target device's config entry."""
    options = {**coordinator.entry.data, **coordinator.entry.options}
    if not options.get("enable_admin_protections", True):
        return

    if call.context and call.context.user_id:
        user = await call.hass.auth.async_get_user(call.context.user_id)
        if user and not user.is_admin:
            _LOGGER.debug(
                "Action blocked for unauthorised user %s: %s", user.name, call.service
            )
            raise ServiceValidationError(
                "Permission Denied: Only parents can execute this service!"
            )
