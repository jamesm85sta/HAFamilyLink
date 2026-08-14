import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from custom_components.familylink.const import (
    DOMAIN,
)

from .client.models import FamilyLinkTarget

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
        children = await coordinator.data.children
        for child in children:
            child_id = child["id"]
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
        children = await coordinator.data.children
        return [FamilyLinkTarget(child["id"], None) for child in children]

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
            _LOGGER.info(identifier)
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
