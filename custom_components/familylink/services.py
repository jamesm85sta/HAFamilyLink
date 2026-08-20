import logging

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from .coordinator import FamilyLinkDataUpdateCoordinator
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers import device_registry as dr

from homeassistant.helpers.storage import Store

import voluptuous as vol
from .const import (
    DOMAIN,
    LOGGER_NAME,
    SERVICE_ADD_TIME_BONUS,
    SERVICE_BLOCK_APP,
    SERVICE_REFRESH_LOCATION,
    SERVICE_RING_DEVICE,
    SERVICE_SET_APP_DAILY_LIMIT,
    SERVICE_UNBLOCK_APP,
)
from .utils.tools import _verify_admin_service
from .helpers import (
    async_resolve_device_ids,
    async_resolve_account_ids,
    extract_ids_from_device,
    get_google_device_ids_from_child_id,
    _get_coordinator_for_target,
)

_LOGGER = logging.getLogger(LOGGER_NAME)

# Service schemas
# TODO: consider focus time service

SCHEMA_BLOCK_APP = vol.Schema(
    {
        vol.Required("package_name"): cv.string,
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_UNBLOCK_APP = vol.Schema(
    {
        vol.Required("package_name"): cv.string,
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_SET_APP_DAILY_LIMIT = vol.Schema(
    {
        vol.Required("package_name"): cv.string,
        vol.Required("minutes"): vol.All(vol.Coerce(int), vol.Range(min=-2, max=1440)),
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

# Time management service schemas
# Note: entity_id is optional - if provided, device_id/child_id are extracted from entity attributes
SCHEMA_ADD_TIME_BONUS = vol.Schema(
    {
        vol.Required("entity_id"): cv.string,
        vol.Required("bonus_minutes"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=1440)
        ),
    }
)

SCHEMA_REFRESH_LOCATION = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

DEV_TEST_SCHEMA = vol.Schema(
    {
        vol.Optional("entity_id"): cv.string,
        vol.Optional("my_value"): cv.Number,
    }
)


async def async_setup_services(
    hass: HomeAssistant, coordinator: FamilyLinkDataUpdateCoordinator
) -> None:
    """Set up services for Family Link."""
    services = [
        # (SERVICE_BLOCK_APP, handle_block_app, SCHEMA_BLOCK_APP),
        # (SERVICE_UNBLOCK_APP, handle_unblock_app, SCHEMA_UNBLOCK_APP),
        # (
        #     SERVICE_SET_APP_DAILY_LIMIT,
        #     handle_set_app_daily_limit,
        #     SCHEMA_SET_APP_DAILY_LIMIT,
        # ),
        # (SERVICE_ADD_TIME_BONUS, handle_add_time_bonus, SCHEMA_ADD_TIME_BONUS),
        # (SERVICE_REFRESH_LOCATION, handle_refresh_location, SCHEMA_REFRESH_LOCATION),
        ("dev_test", handle_dev_test, DEV_TEST_SCHEMA),
    ]
    for service_name, handler, schema in services:
        if not hass.services.has_service(DOMAIN, service_name):
            hass.services.async_register(DOMAIN, service_name, handler, schema=schema)

    _LOGGER.debug("Family Link services registered")


# async def handle_block_app(call: ServiceCall) -> None:
#     """Handle block_app service call."""
#     hass = call.hass
#     _require_client()
#     package_name = call.data["package_name"]
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     try:
#         if child_id:
#             # Apply to specific child
#             _LOGGER.info(
#                 f"Service called: block_app for {package_name} (child_id: {child_id})"
#             )
#             success = await coordinator.client.async_block_app(
#                 package_name, account_id=child_id
#             )
#             if success:
#                 _LOGGER.info(
#                     f"Successfully blocked app: {package_name} for child {child_id}"
#                 )
#             else:
#                 _LOGGER.error(
#                     f"Failed to block app: {package_name} for child {child_id}"
#                 )
#         else:
#             # Apply to ALL supervised children
#             _LOGGER.info(f"Service called: block_app for {package_name} (all children)")
#             children = await coordinator.client.async_get_all_supervised_children()
#             success_count = 0
#             fail_count = 0

#             for child in children:
#                 child_account_id = child["id"]
#                 child_name = child["name"]
#                 result = await coordinator.client.async_block_app(
#                     package_name, account_id=child_account_id
#                 )
#                 if result:
#                     success_count += 1
#                     _LOGGER.info(
#                         f"Successfully blocked app: {package_name} for {child_name}"
#                     )
#                 else:
#                     fail_count += 1
#                     _LOGGER.error(
#                         f"Failed to block app: {package_name} for {child_name}"
#                     )

#             _LOGGER.info(
#                 f"Block app {package_name}: {success_count} succeeded, {fail_count} failed"
#             )

#         await coordinator.async_request_refresh()
#     except Exception as err:
#         _LOGGER.error(f"Error blocking app {package_name}: {err}")
#         raise


# async def handle_unblock_app(call: ServiceCall) -> None:
#     """Handle unblock_app service call."""
#     app_list = call.data["app_list"]
#     device_id = call.data.get("entity_id")
#     coordinator = _get_coordinator_for_target(call.hass, device_id=device_id)
#     try:
#         if not device_id:
#             child_id = None
#         else:
#             child_id, g_device_id = extract_ids_from_device(call.hass, device_id)

#         success = await coordinator.client.async_unblock_app(
#             app_names=app_list, child_id=child_id
#         )

#         await coordinator.async_request_refresh()

#         if not success:
#             _LOGGER.error(
#                 "Problem unblocking apps",
#             )
#     except Exception as err:
#         _LOGGER.error("Error unblocking app: %s", err)
#         raise


# async def handle_set_app_daily_limit(call: ServiceCall) -> None:
#     """Handle set_app_daily_limit service call."""
#     _require_client()
#     package_name = call.data["package_name"]
#     minutes = call.data["minutes"]
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     try:
#         if child_id:
#             # Apply to specific child
#             _LOGGER.info(
#                 f"Service called: set_app_daily_limit for {package_name} = {minutes} min (child_id: {child_id})"
#             )
#             success = await coordinator.client.async_set_app_daily_limit(
#                 package_name, minutes, account_id=child_id
#             )
#             if success:
#                 _LOGGER.info(
#                     f"Successfully set app daily limit: {package_name} = {minutes} min for child {child_id}"
#                 )
#             else:
#                 _LOGGER.error(
#                     f"Failed to set app daily limit: {package_name} for child {child_id}"
#                 )
#         else:
#             # Apply to ALL supervised children
#             _LOGGER.info(
#                 f"Service called: set_app_daily_limit for {package_name} = {minutes} min (all children)"
#             )
#             children = await coordinator.client.async_get_all_supervised_children()
#             success_count = 0
#             fail_count = 0

#             for child in children:
#                 child_account_id = child["id"]
#                 child_name = child["name"]
#                 result = await coordinator.client.async_set_app_daily_limit(
#                     package_name, minutes, account_id=child_account_id
#                 )
#                 if result:
#                     success_count += 1
#                     _LOGGER.info(
#                         f"Successfully set app daily limit: {package_name} = {minutes} min for {child_name}"
#                     )
#                 else:
#                     fail_count += 1
#                     _LOGGER.error(
#                         f"Failed to set app daily limit: {package_name} for {child_name}"
#                     )

#             _LOGGER.info(
#                 f"Set app daily limit {package_name}: {success_count} succeeded, {fail_count} failed"
#             )

#         await coordinator.async_request_refresh()
#     except Exception as err:
#         _LOGGER.error(f"Error setting app daily limit for {package_name}: {err}")
#         raise


# async def handle_add_time_bonus(call: ServiceCall) -> None:
#     """Handle add_time_bonus service call."""
#     _require_client()
#     bonus_minutes = call.data["bonus_minutes"]

#     # Get device_id and child_id from entity or direct parameters
#     device_id = call.data.get("entity_id")
#     if not device_id:
#         raise ValueError(
#             "device_id is required. Either select an entity or provide device_id manually."
#         )
#     child_id, g_device_id = extract_ids_from_device(hass, device_id)

#     _LOGGER.info(
#         f"Service called: add_time_bonus ({bonus_minutes} minutes) for device {device_id}"
#     )

#     try:
#         success = await coordinator.client.async_add_time_bonus(
#             bonus_minutes=bonus_minutes, device_id=g_device_id, account_id=child_id
#         )
#         if success:
#             _LOGGER.info(
#                 f"Successfully added {bonus_minutes} minutes bonus to device {device_id}"
#             )
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error(f"Failed to add time bonus to device {device_id}")
#     except Exception as err:
#         _LOGGER.error(f"Error adding time bonus: {err}")
#         raise

# async def handle_refresh_location(call: ServiceCall) -> None:
#     """Handle refresh_location service call - request fresh location from device."""
#     _require_client()
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     try:
#         if child_id:
#             _LOGGER.info(f"Service called: refresh_location (child_id: {child_id})")
#             location = await coordinator.client.async_get_location(
#                 account_id=child_id, refresh=True
#             )
#             if location:
#                 _LOGGER.info(
#                     f"Successfully refreshed location for child {child_id}: ({location['latitude']}, {location['longitude']})"
#                 )
#             else:
#                 _LOGGER.warning(f"No location data returned for child {child_id}")
#         else:
#             # Refresh location for ALL supervised children
#             _LOGGER.info("Service called: refresh_location (all children)")
#             children = await coordinator.client.async_get_all_supervised_children()
#             for child in children:
#                 child_account_id = child["id"]
#                 child_name = child["name"]
#                 location = await coordinator.client.async_get_location(
#                     account_id=child_account_id, refresh=True
#                 )
#                 if location:
#                     _LOGGER.info(
#                         f"Successfully refreshed location for {child_name}: ({location['latitude']}, {location['longitude']})"
#                     )
#                 else:
#                     _LOGGER.warning(f"No location data returned for {child_name}")

#         await coordinator.async_request_refresh()
#     except Exception as err:
#         _LOGGER.error(f"Error refreshing location: {err}")
#         raise


# async def handle_dismiss_notification(call):
#         notif_id = call.data.get("notification_id")
#         coordinator = _get_coordinator_for_target(call.hass, device_id=device_id)

#         # Add to the local blocklist
#         coordinator.dismissed_ids.add(notif_id)

#         # Save to disk so it survives HA restarts
#         await coordinator.store.async_save({
#             "dismissed_ids": list(coordinator.dismissed_ids)
#         })

#         # Force the UI to update immediately
#         coordinator.async_set_updated_data(coordinator.data)


async def handle_dev_test(call: ServiceCall) -> None:
    device_id = call.data.get("entity_id")

    coordinator = _get_coordinator_for_target(call.hass, device_id=device_id)

    from .helpers import extract_ids_from_device

    target = extract_ids_from_device(call.hass, device_id, False)
    # coordinator.client.school_time_manager.slot_res.clear_cache(child_id)
    result = await coordinator.client.devices.async_get_location(
        target.account_id, True
    )
    _LOGGER.debug(result)


async def async_unload_services(hass: HomeAssistant) -> None:
    """Unload all Family Link services when the last entry unloads."""
    services = [
        # SERVICE_BLOCK_APP,
        SERVICE_UNBLOCK_APP,
        # SERVICE_SET_APP_DAILY_LIMIT,
        # SERVICE_ADD_TIME_BONUS,
        # SERVICE_REFRESH_LOCATION,
        SERVICE_RING_DEVICE,
        "dev_test",
    ]
    for service_name in services:
        hass.services.async_remove(DOMAIN, service_name)
    _LOGGER.debug("Family Link services unregistered")
