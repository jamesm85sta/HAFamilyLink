import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .client.models import FamilyLinkTarget
from .const import (
    DOMAIN,
)
from .coordinator import FamilyLinkDataUpdateCoordinator
from .exceptions import FamilyLinkException

_LOGGER = logging.getLogger(__name__)


async def async_resolve_device_ids(
    hass: HomeAssistant, coordinator: DataUpdateCoordinator, device_ids: str | list[str]
) -> list[FamilyLinkTarget]:
    """Resolve a device ID, comma-separated IDs, list of IDs, or 'all'
    into a unique list of [account_id, google_device_id] pairs.

    Args:
        device_ids: Target identifier(s) provided via service call.

    Returns:
        A deduplicated list of tuples containing (account_id, google_device_id).

    Raises:
        ServiceValidationError: If input validation fails or no valid devices can be resolved.
    """
    if not device_ids:
        raise ValueError("A device ID must be supplied.")

    if isinstance(device_ids, str):
        device_id_list = [d.strip() for d in device_ids.split(",") if d.strip()]
    elif isinstance(device_ids, list):
        device_id_list = [str(d).strip() for d in device_ids if str(d).strip()]
    else:
        raise TypeError(
            "Device IDs must be a string, comma-separated string, or a list."
        )

    if not device_id_list:
        raise ValueError("No valid device IDs found.")

    # Use a set of tuples to automatically handle deduplication
    resolved_pairs = set()

    # Check for the 'all' keyword
    if any(item.lower() == "all" for item in device_id_list):
        children = coordinator.data.family.children.values()
        for child in children:
            child_id = child.id
            childs_devices = get_google_device_ids_from_child_id(hass, child_id)
            for g_device_id in childs_devices:
                resolved_pairs.add((child_id, g_device_id))
    else:
        for device in device_id_list:
            target = extract_ids_from_device(hass, device, require_device_id=False)
            if (
                not target.device_id
            ):  # Assume this is a child, find all of their devices
                childs_devices = get_google_device_ids_from_child_id(
                    hass, target.account_id
                )
                for g_dev in childs_devices:
                    resolved_pairs.add((target.account_id, g_dev))
            else:
                resolved_pairs.add((target.account_id, target.device_id))

    if not resolved_pairs:
        raise ValueError(
            "Could not resolve any valid account IDs from the selected devices."
        )
    # Convert back to list of lists for downstream consumption
    return [FamilyLinkTarget(child, dev) for child, dev in resolved_pairs]


async def async_resolve_account_ids(
    hass, coordinator, device_ids: str | list[str]
) -> list[FamilyLinkTarget]:
    """Resolve a device ID, comma-separated IDs, list of IDs, or 'all'
    into a unique list of account IDs.

    Args:
        device_ids: Target identifier(s) provided via service call.

    Returns:
        A deduplicated list of account/child ID strings.

    Raises:
        ServiceValidationError: If inputs are empty, invalidly formatted, or unresolvable.
    """
    if not device_ids:
        raise ValueError(
            "A device or child ID must be supplied, or use 'all' to apply to all children."
        )

    if isinstance(device_ids, str):
        device_id_list = [d.strip() for d in device_ids.split(",") if d.strip()]
    elif isinstance(device_ids, list):
        device_id_list = [str(d).strip() for d in device_ids if str(d).strip()]
    else:
        raise TypeError(
            "Device IDs must be a string, comma-separated string, or a list."
        )

    if not device_id_list:
        raise ValueError("No valid device IDs found.")

    # Check for the 'all' keyword
    if any(item.lower() == "all" for item in device_id_list):
        children = coordinator.data.children
        return [FamilyLinkTarget(child.id, None) for child in children]

    target_list = []
    for device in device_id_list:
        target = extract_ids_from_device(hass, device, require_device_id=False)
        if target and target not in target_list:
            target_list.append(target)

    if not target_list:
        raise ValueError(
            "Could not resolve any valid account IDs from the selected devices."
        )

    return target_list


def extract_ids_from_device(
    hass: HomeAssistant, ha_device_id: str, require_device_id: bool = True
) -> FamilyLinkTarget:
    """Extract google_device_id and child_id from Home Assistant entity attributes.

    Args:
        ha_device_id: A device id from Home Assistant, NOT the Google device id.
        require_device_id: If True, raises error if a physical device_id is not
        found; False if you only need the child_id.

    Returns:
        Tuple of (child_id, google_device_id) - google_device_id may be None if account-level.

    Raises:
        ServiceValidationError: If the device cannot be found in the registry or
        lacks required identifiers.
    """

    if not ha_device_id:
        raise ValueError("Please select a device.")

    if "." in ha_device_id:
        ent_reg = er.async_get(hass)
        entity_entry = ent_reg.async_get(ha_device_id)
        if entity_entry and entity_entry.device_id:
            ha_device_id = entity_entry.device_id
        else:
            raise ValueError(
                f"Entity '{ha_device_id}' is not linked to a valid device."
            )

    # 2. Look up the device in the Home Assistant Device Registry
    dev_reg = dr.async_get(hass)
    device_entry = dev_reg.async_get(ha_device_id)
    if not device_entry:
        raise ValueError("Selected device not found in the registry.")

    # 3. Extract the Google device_id and child_id from the hidden identifiers
    google_device_id = None
    child_id = None
    for identifier in device_entry.identifiers:
        if identifier[0] == DOMAIN:
            parts = identifier[1].split("_", 1)
            if len(parts) == 2:
                child_id, google_device_id = parts
            elif len(parts) == 1:
                child_id = parts[0]
            break
    if not child_id:
        raise ValueError(
            f"Could not extract a Family Link Child ID from device '{device_entry.name}'. "
            "Is it a valid Family Link device?"
        )

    if require_device_id and not google_device_id:
        raise ValueError(
            f"""The selected device '{device_entry.name}' is an account-level
                device - probably a child. This specific service requires you to
                select a physical device (e.g., a phone or tablet)."""
        )
    return FamilyLinkTarget(account_id=child_id, device_id=google_device_id)


def get_google_device_ids_from_child_id(
    hass: HomeAssistant, child_id: str
) -> list[str]:
    """Extract all Google device IDs associated with a specific
    child ID from the local Home Assistant Device Registry.

    Args:
        hass: Home Assistant instance.
        child_id: The unique Family Link child account ID.

    Returns:
        A list of physical Google device ID strings linked to the specified child.
    """
    dev_reg = dr.async_get(hass)
    google_device_ids = []

    for dev_entry in dev_reg.devices.values():
        for identifier in dev_entry.identifiers:
            if identifier[0] == DOMAIN:
                parts = identifier[1].split("_", 1)
                # Check if this identifier belongs to the target child
                # and has a physical device part
                if parts[0] == child_id and len(parts) == 2:
                    google_device_ids.append(parts[1])
                    break

    return google_device_ids


def _get_coordinator_for_target(
    hass: HomeAssistant,
    entity_id: str | None = None,
    device_id: str | None = None,
    child_id: str | None = None,
) -> FamilyLinkDataUpdateCoordinator:
    """Find the correct coordinator with optimized registry lookups."""
    domain_data = hass.data.get(DOMAIN, {})
    if not domain_data:
        raise ServiceValidationError("Family Link integration is not loaded.")
    target_entry_id = None
    # 1. Resolve via Entity Registry
    if entity_id:
        ent_reg = er.async_get(hass)
        entity_entry = ent_reg.async_get(entity_id)
        if entity_entry:
            if entity_entry.platform != DOMAIN:
                raise ServiceValidationError(
                    f"Entity '{entity_id}' does not belong to the Family Link integration."
                )
            target_entry_id = entity_entry.config_entry_id
    # 2. Resolve via Device Registry (Optimized)
    if not target_entry_id and device_id:
        if "." in device_id:
            ent_reg = er.async_get(hass)
            entity_entry = ent_reg.async_get(device_id)
            if entity_entry and entity_entry.device_id:
                device_id = entity_entry.device_id
        dev_reg = dr.async_get(hass)
        device_entry = dev_reg.async_get(device_id)
        if device_entry:
            for entry_id in device_entry.config_entries:
                if entry_id in domain_data:
                    target_entry_id = entry_id
                    break

            if not target_entry_id:
                raise ServiceValidationError(
                    f"Device '{device_id}' does not belong to the Family Link integration."
                )
    # 3. Return Coordinator if pinpointed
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
    # If entity/device were explicitly passed but failed to resolve, abort.
    if entity_id or device_id:
        raise ServiceValidationError(
            "Provided entity or device could not be resolved in the Home Assistant registry."
        )
    # 4. Fallback: Resolve via Child ID
    if child_id:
        matched_coordinators = []
        for coord in domain_data.values():
            if coord and coord.data and getattr(coord.data, "family", None):
                if child_id in coord.data.family.children:
                    matched_coordinators.append(coord)

        if len(matched_coordinators) == 1:
            coordinator = matched_coordinators[0]
            if coordinator.client is None:
                raise FamilyLinkException("Family Link client is not connected.")
            return coordinator
        elif len(matched_coordinators) > 1:
            raise ServiceValidationError(
                "This child account exists in multiple configurations. "
                "You must provide an 'entity_id' or 'device_id' to specify the target."
            )
        else:
            raise ServiceValidationError(
                f"Could not find child account '{child_id}' in any configuration."
            )

    # 5. Final fallback: Global domain call
    if len(domain_data) == 1:
        coordinator = next(iter(domain_data.values()))
        if coordinator.client is None:
            raise FamilyLinkException("Family Link client is not connected.")
        return coordinator
    elif len(domain_data) > 1:
        raise ServiceValidationError(
            "Multiple Family Link accounts are configured. You must provide an target ID."
        )

    raise ServiceValidationError(
        "Could not determine which Family Link account to target."
    )
