import logging

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from .exceptions import FamilyLinkException
from .coordinator import FamilyLinkDataUpdateCoordinator
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

import voluptuous as vol
from .const import (
    DOMAIN,
    LOGGER_NAME,
    SERVICE_ADD_TIME_BONUS,
    SERVICE_BLOCK_APP,
    SERVICE_DISABLE_BEDTIME,
    SERVICE_DISABLE_DAILY_LIMIT,
    SERVICE_DISABLE_SCHOOL_TIME,
    SERVICE_ENABLE_BEDTIME,
    SERVICE_ENABLE_DAILY_LIMIT,
    SERVICE_ENABLE_SCHOOL_TIME,
    SERVICE_REFRESH_LOCATION,
    SERVICE_RING_DEVICE,
    SERVICE_SET_APP_DAILY_LIMIT,
    SERVICE_SET_BEDTIME,
    SERVICE_SET_DAILY_LIMIT,
    SERVICE_UNBLOCK_APP,
)
from .utils.tools import _verify_admin_service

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

SCHEMA_ENABLE_BEDTIME = vol.Schema(
    {
        vol.Optional("entity_id"): cv.string,
    }
)

SCHEMA_DISABLE_BEDTIME = vol.Schema(
    {
        vol.Optional("entity_id"): cv.string,
    }
)

SCHEMA_ENABLE_SCHOOL_TIME = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_DISABLE_SCHOOL_TIME = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_ENABLE_DAILY_LIMIT = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_DISABLE_DAILY_LIMIT = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_SET_DAILY_LIMIT = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("device_id"): cv.string,
        vol.Required("daily_minutes"): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=1440)
        ),
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_SET_BEDTIME = vol.Schema(
    {
        vol.Required("start_time"): vol.Match(r"^\d{1,2}:\d{2}$"),
        vol.Required("end_time"): vol.Match(r"^\d{1,2}:\d{2}$"),
        vol.Optional("day"): vol.All(vol.Coerce(int), vol.Range(min=1, max=7)),
        vol.Optional("scope", default="weekly"): vol.In(["weekly", "today"]),
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_REFRESH_LOCATION = vol.Schema(
    {
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("child_id"): cv.string,
    }
)

SCHEMA_RING_DEVICE = vol.Schema(
    {
        vol.Required("entity_id"): cv.string,
    }
)
DEV_TEST_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.string,
        vol.Optional("my_value"): cv.Number,
    }
)


def extract_ids_from_device(
    hass: HomeAssistant, ha_device_id: str, require_device_id: bool = True
):
    """Extract google_device_id and child_id from entity attributes.

    Args:
            hass: Home Assistant instance
            ha_device_id: A device id from home assistant NOT the google device id,
            require_device_id: If True, raises error if device_id not found False if you only need the child id.

    Returns:
            Tuple of (device_id, child_id) - either or both may be None

    Raises:#TODO
    """

    if not ha_device_id:
        raise ServiceValidationError("Please select a device.")

    # 2. Look up the device in the Home Assistant Device Registry
    dev_reg = dr.async_get(hass)
    device_entry = dev_reg.async_get(ha_device_id)
    if not device_entry:
        raise ServiceValidationError("Selected device not found in the registry.")

    # 3. Extract the Google device_id and child_id from the hidden identifiers
    google_device_id = None
    child_id = None
    for identifier in device_entry.identifiers:
        if identifier[0] == DOMAIN:
            _LOGGER.info(identifier)
            parts = identifier[1].split("_", 1)
            if len(parts) == 2:
                child_id, google_device_id = parts
            elif len(parts) == 1:
                child_id = parts[0]
            break
    if not child_id:
        raise ServiceValidationError(
            f"Could not extract a Family Link Child ID from device '{device_entry.name}'. "
            "Is it a valid Family Link device?"
        )

    if require_device_id and not google_device_id:
        raise ServiceValidationError(
            f"The selected device '{device_entry.name}' is an account-level device - probably a child."
            "This specific service requires you to select a physical device (e.g., a phone or tablet)."
        )
    return child_id, google_device_id


def extract_ids_from_entity(
    hass: HomeAssistant,
    entity_id: str | None,
    require_device_id: bool = False,
    coordinator: FamilyLinkDataUpdateCoordinator | None = None,
) -> tuple[str | None, str | None]:
    """Extract device_id and child_id from entity attributes.

    Args:
            hass: Home Assistant instance
            entity_id: Entity ID to get attributes from
            require_device_id: If True, raises error if device_id not found

    Returns:
            Tuple of (device_id, child_id) - either or both may be None

    Raises:
            ValueError: If entity not found or required attributes missing
    """
    if not entity_id:
        return None, None

    state = hass.states.get(entity_id)
    if not state:
        raise ServiceValidationError(f"Entity '{entity_id}' not found.")

    attributes = state.attributes
    device_id = attributes.get("device_id")
    child_id = attributes.get("child_id")

    if (
        require_device_id
        and not device_id
        and child_id
        and coordinator
        and coordinator.data
    ):
        for child in coordinator.data.get("children_data", []):
            if child.get("child_id") == child_id:
                devices = child.get("devices", [])
                if len(devices) == 1:
                    # Auto-assign if the child has exactly 1 device
                    device_id = devices[0].get("id")
                    _LOGGER.debug(
                        f"Auto-resolved device_id '{device_id}' for child '{child_id}' from entity '{entity_id}'"
                    )
                    break

    if require_device_id and not device_id:
        raise ServiceValidationError(
            f"The selected entity '{state.name or entity_id}' is a child-level switch and is not linked to a specific physical device. "
            "Please select a specific device entity (e.g., Ben's Phone) or provide device_id manually."
        )
    return device_id, child_id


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
        # (SERVICE_ENABLE_BEDTIME, handle_enable_bedtime, SCHEMA_ENABLE_BEDTIME),
        # (SERVICE_DISABLE_BEDTIME, handle_disable_bedtime, SCHEMA_DISABLE_BEDTIME),
        # (
        #     SERVICE_ENABLE_SCHOOL_TIME,
        #     handle_enable_school_time,
        #     SCHEMA_ENABLE_SCHOOL_TIME,
        # ),
        # (
        #     SERVICE_DISABLE_SCHOOL_TIME,
        #     handle_disable_school_time,
        #     SCHEMA_DISABLE_SCHOOL_TIME,
        # ),
        # (
        #     SERVICE_ENABLE_DAILY_LIMIT,
        #     handle_enable_daily_limit,
        #     SCHEMA_ENABLE_DAILY_LIMIT,
        # ),
        # (
        #     SERVICE_DISABLE_DAILY_LIMIT,
        #     handle_disable_daily_limit,
        #     SCHEMA_DISABLE_DAILY_LIMIT,
        # ),
        # (SERVICE_SET_DAILY_LIMIT, handle_set_daily_limit, SCHEMA_SET_DAILY_LIMIT),
        # (SERVICE_SET_BEDTIME, handle_set_bedtime, SCHEMA_SET_BEDTIME),
        # (SERVICE_REFRESH_LOCATION, handle_refresh_location, SCHEMA_REFRESH_LOCATION),
        (SERVICE_RING_DEVICE, handle_ring_device, SCHEMA_RING_DEVICE),
        ("dev_test", handle_dev_test, DEV_TEST_SCHEMA),
    ]
    for service_name, handler, schema in services:
        if not hass.services.has_service(DOMAIN, service_name):
            hass.services.async_register(DOMAIN, service_name, handler, schema=schema)

    _LOGGER.debug("Family Link services registered")


def _get_coordinator_for_target(
    hass: HomeAssistant,
    entity_id: str | None = None,
    device_id: str | None = None,
    child_id: str | None = None,
) -> FamilyLinkDataUpdateCoordinator:
    """Find the correct coordinator.

    Args:
            hass: Home Assistant instance
            entity_id: Entity ID for the e.g. switch or button being engaged with
            device_id: Prefered - the home assistant device id for the service to run on.
            child_id: Last resoty - may cause issues if child is added to multiple google accounts in home assistant.

    Returns:
            FamilyLinkDataUpdateCoordinator
    """
    domain_data = hass.data.get(DOMAIN, {})
    if not domain_data:
        raise ServiceValidationError("Family Link integration is not loaded.")

    target_entry_id = None

    # 1. Resolve via Entity Registry
    if entity_id:
        ent_reg = er.async_get(hass)
        entity_entry = ent_reg.async_get(entity_id)
        if entity_entry:
            # STRICT CHECK: Ensure the entity actually belongs to Family Link
            if entity_entry.platform != DOMAIN:
                raise ServiceValidationError(
                    f"Entity '{entity_id}' does not belong to the Family Link integration."
                )
            target_entry_id = entity_entry.config_entry_id

    # 2. Resolve via Device Registry
    if not target_entry_id and device_id:
        dev_reg = dr.async_get(hass)
        device_entry = dev_reg.async_get(device_id)
        if device_entry:
            found_domain = False
            for entry_id in device_entry.config_entries:
                entry = hass.config_entries.async_get_entry(entry_id)
                if entry and entry.domain == DOMAIN:
                    target_entry_id = entry_id
                    found_domain = True
                    break
            if not found_domain:
                raise ServiceValidationError(
                    f"Device '{device_id}' does not belong to the Family Link integration."
                )

    # 3. If we successfully pinpointed a config entry via registry, fetch its coordinator
    if target_entry_id:
        if target_entry_id in domain_data:
            coordinator = domain_data[target_entry_id]
            if coordinator.client is None:
                raise FamilyLinkException("Family Link client is not connected.")
            return coordinator
        else:
            raise ServiceValidationError(
                "The target Family Link account is currently unavailable."
            )

    # If an entity or device was explicitly passed but could not be resolved, ABORT.
    # Do not let invalid targets cascade into global fallbacks.
    if entity_id or device_id:
        raise ServiceValidationError(
            "Provided entity or device could not be resolved in the Home Assistant registry."
        )

    # 4. Fallback: If ONLY child_id is provided, search safely for collisions
    if child_id:
        matched_coordinators = []
        for coord in domain_data.values():
            if coord and coord.data:
                for child in coord.data.get("children_data", []):
                    if child.get("child_id") == child_id:
                        matched_coordinators.append(coord)
                        break

        if len(matched_coordinators) == 1:
            coordinator = matched_coordinators[0]
            if coordinator.client is None:
                raise FamilyLinkException("Family Link client is not connected.")
            return coordinator
        elif len(matched_coordinators) > 1:
            raise ServiceValidationError(
                "This child account exists in multiple Family Link configurations. "
                "You must provide an 'entity_id' or 'device_id' to specify which parent account to use."
            )
        else:
            raise ServiceValidationError(
                f"Could not find child account '{child_id}' in any configuration."
            )

    # 5. Final fallback: If no IDs were passed at all (e.g., a global domain call)
    if len(domain_data) == 1:
        coordinator = next(iter(domain_data.values()))
        if coordinator.client is None:
            raise FamilyLinkException(
                "Family Link client is not connected. Please re-authenticate via the add-on."
            )
        return coordinator
    elif len(domain_data) > 1:
        raise ServiceValidationError(
            "Multiple Family Link accounts are configured. You must provide an entity, device, or child ID."
        )

    raise ServiceValidationError(
        "Could not determine which Family Link account to target."
    )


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
#                 f"Service called: unblock_app for {package_name} (child_id: {child_id})"
#             )
#             success = await coordinator.client.async_unblock_app(
#                 package_name, account_id=child_id
#             )
#             if success:
#                 _LOGGER.info(
#                     f"Successfully unblocked app: {package_name} for child {child_id}"
#                 )
#             else:
#                 _LOGGER.error(
#                     f"Failed to unblock app: {package_name} for child {child_id}"
#                 )
#         else:
#             # Apply to ALL supervised children
#             _LOGGER.info(
#                 f"Service called: unblock_app for {package_name} (all children)"
#             )
#             children = await coordinator.client.async_get_all_supervised_children()
#             success_count = 0
#             fail_count = 0

#             for child in children:
#                 child_account_id = child["id"]
#                 child_name = child["name"]
#                 result = await coordinator.client.async_unblock_app(
#                     package_name, account_id=child_account_id
#                 )
#                 if result:
#                     success_count += 1
#                     _LOGGER.info(
#                         f"Successfully unblocked app: {package_name} for {child_name}"
#                     )
#                 else:
#                     fail_count += 1
#                     _LOGGER.error(
#                         f"Failed to unblock app: {package_name} for {child_name}"
#                     )

#             _LOGGER.info(
#                 f"Unblock app {package_name}: {success_count} succeeded, {fail_count} failed"
#             )

#         await coordinator.async_request_refresh()
#     except Exception as err:
#         _LOGGER.error(f"Error unblocking app {package_name}: {err}")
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


# async def handle_enable_bedtime(call: ServiceCall) -> None:
#     """Handle enable_bedtime service call."""
#     _require_client()
#     device_id = call.data.get("entity_id")

#     if not device_id:
#         raise ValueError(
#             "device_id is required. Either select an entity or provide device_id manually."
#         )

#     child_id, _ = extract_ids_from_device(hass, device_id, False)

#     _LOGGER.info("Service called: enable_bedtime")

#     try:
#         success = await coordinator.client.async_enable_bedtime(account_id=child_id)
#         if success:
#             _LOGGER.info("Successfully enabled bedtime")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to enable bedtime")
#     except Exception as err:
#         _LOGGER.error(f"Error enabling bedtime: {err}")
#         raise


# async def handle_disable_bedtime(call: ServiceCall) -> None:
#     """Handle disable_bedtime service call."""
#     _require_client()
#     device_id = call.data.get("entity_id")

#     if not device_id:
#         raise ValueError(
#             "device_id is required. Either select an entity or provide device_id manually."
#         )

#     child_id, _ = extract_ids_from_device(hass, device_id, False)

#     try:
#         success = await coordinator.client.async_disable_bedtime(account_id=child_id)
#         if success:
#             _LOGGER.info("Successfully disabled bedtime")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to disable bedtime")
#     except Exception as err:
#         _LOGGER.error(f"Error disabling bedtime: {err}")
#         raise


# async def handle_enable_school_time(call: ServiceCall) -> None:
#     """Handle enable_school_time service call."""
#     _require_client()
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     _LOGGER.info("Service called: enable_school_time")

#     try:
#         success = await coordinator.client.async_enable_school_time(account_id=child_id)
#         if success:
#             _LOGGER.info("Successfully enabled school time")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to enable school time")
#     except Exception as err:
#         _LOGGER.error(f"Error enabling school time: {err}")
#         raise


# async def handle_disable_school_time(call: ServiceCall) -> None:
#     """Handle disable_school_time service call."""
#     _require_client()
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     _LOGGER.info("Service called: disable_school_time")

#     try:
#         success = await coordinator.client.async_disable_school_time(
#             account_id=child_id
#         )
#         if success:
#             _LOGGER.info("Successfully disabled school time")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to disable school time")
#     except Exception as err:
#         _LOGGER.error(f"Error disabling school time: {err}")
#         raise


# async def handle_enable_daily_limit(call: ServiceCall) -> None:
#     """Handle enable_daily_limit service call."""
#     _require_client()
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     _LOGGER.info("Service called: enable_daily_limit")

#     try:
#         success = await coordinator.client.async_enable_daily_limit(account_id=child_id)
#         if success:
#             _LOGGER.info("Successfully enabled daily limit")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to enable daily limit")
#     except Exception as err:
#         _LOGGER.error(f"Error enabling daily limit: {err}")
#         raise


# async def handle_disable_daily_limit(call: ServiceCall) -> None:
#     """Handle disable_daily_limit service call."""
#     _require_client()
#     entity_id = call.data.get("entity_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract child_id from entity attributes
#     if entity_id and not child_id:
#         _, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, coordinator=coordinator
#         )
#         child_id = extracted_child_id

#     _LOGGER.info("Service called: disable_daily_limit")

#     try:
#         success = await coordinator.client.async_disable_daily_limit(
#             account_id=child_id
#         )
#         if success:
#             _LOGGER.info("Successfully disabled daily limit")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to disable daily limit")
#     except Exception as err:
#         _LOGGER.error(f"Error disabling daily limit: {err}")
#         raise


# async def handle_set_daily_limit(call: ServiceCall) -> None:
#     """Handle set_daily_limit service call."""
#     _require_client()
#     daily_minutes = call.data["daily_minutes"]

#     # Get device_id and child_id from entity or direct parameters
#     entity_id = call.data.get("entity_id")
#     device_id = call.data.get("device_id")
#     child_id = call.data.get("child_id")

#     # If entity_id provided, extract IDs from entity attributes
#     if entity_id:
#         extracted_device_id, extracted_child_id = extract_ids_from_entity(
#             hass, entity_id, require_device_id=True, coordinator=coordinator
#         )
#         device_id = device_id or extracted_device_id
#         child_id = child_id or extracted_child_id

#     if not device_id:
#         raise ValueError(
#             "device_id is required. Either select an entity or provide device_id manually."
#         )

#     _LOGGER.info(
#         f"Service called: set_daily_limit ({daily_minutes} minutes) for device {device_id}"
#     )

#     try:
#         success = await coordinator.client.async_set_daily_limit(
#             daily_minutes=daily_minutes, device_id=device_id, account_id=child_id
#         )
#         if success:
#             _LOGGER.info(
#                 f"Successfully set daily limit to {daily_minutes} minutes for device {device_id}"
#             )
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error(f"Failed to set daily limit for device {device_id}")
#     except Exception as err:
#         _LOGGER.error(f"Error setting daily limit: {err}")
#         raise


# async def handle_set_bedtime(call: ServiceCall) -> None:
#     """Handle set_bedtime service call."""
#     _require_client()
#     start_time = call.data["start_time"]
#     end_time = call.data["end_time"]
#     day = call.data.get("day")  # Optional, defaults to today
#     scope = call.data.get("scope", "weekly")
#     child_id = call.data.get("child_id")

#     # Convert day to int if provided as string (from UI selector)
#     if day is not None:
#         day = int(day)

#     _LOGGER.info(
#         f"Service called: set_bedtime ({start_time}-{end_time}) for day={day or 'today'} scope={scope}"
#     )

#     try:
#         success = await coordinator.client.async_set_bedtime(
#             start_time=start_time,
#             end_time=end_time,
#             day=day,
#             account_id=child_id,
#             scope=scope,
#         )
#         if success:
#             _LOGGER.info(f"Successfully set bedtime {start_time}-{end_time}")
#             await coordinator.async_request_refresh()
#         else:
#             _LOGGER.error("Failed to set bedtime")
#     except Exception as err:
#         _LOGGER.error(f"Error setting bedtime: {err}")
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


async def handle_ring_device(call: ServiceCall) -> None:
    """Handle ring_device service call - make the device sound."""
    # await _verify_admin_service(call)
    device_id = call.data.get("entity_id")
    hass = call.hass

    coordinator = _get_coordinator_for_target(hass, device_id=device_id)

    if not device_id:
        raise ValueError(
            "device_id is required. Either select an entity or provide device_id manually."
        )

    child_id, g_device_id = extract_ids_from_device(hass, device_id)

    _LOGGER.info(f"Service called: ring_device for device {device_id}")

    try:
        success = await coordinator.client.async_ring_device(
            device_id=g_device_id,
            child_id=child_id,
        )
        if success:
            _LOGGER.info(f"Successfully rang device {device_id}")
        else:
            _LOGGER.error(f"Failed to ring device {device_id}")
    except Exception as err:
        _LOGGER.error(f"Error ringing device: {err}")
        raise


async def handle_dev_test(call: ServiceCall) -> None:
    device_id = call.data.get("entity_id")
    coordinator = _get_coordinator_for_target(call.hass, device_id=device_id)

    enable = True if call.data.get("my_value") == 1 else False
    await coordinator.client.async_set_restricted_app_mode(enable=enable)


async def async_unload_services(hass: HomeAssistant) -> None:
    """Unload all Family Link services when the last entry unloads."""
    services = [
        # SERVICE_BLOCK_APP,
        # SERVICE_UNBLOCK_APP,
        # SERVICE_SET_APP_DAILY_LIMIT,
        # SERVICE_ADD_TIME_BONUS,
        # SERVICE_ENABLE_BEDTIME,
        # SERVICE_DISABLE_BEDTIME,
        # SERVICE_ENABLE_SCHOOL_TIME,
        # SERVICE_DISABLE_SCHOOL_TIME,
        # SERVICE_ENABLE_DAILY_LIMIT,
        # SERVICE_DISABLE_DAILY_LIMIT,
        # SERVICE_SET_DAILY_LIMIT,
        # SERVICE_SET_BEDTIME,
        # SERVICE_REFRESH_LOCATION,
        SERVICE_RING_DEVICE,
        "dev_test",
    ]
    for service_name in services:
        hass.services.async_remove(DOMAIN, service_name)
    _LOGGER.debug("Family Link services unregistered")
