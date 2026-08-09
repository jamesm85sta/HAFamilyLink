from typing import Any, TYPE_CHECKING

import logging
from custom_components.familylink.const import (
    LOGGER_NAME,
)
from .const import BASE_URL

if TYPE_CHECKING:
    from .FamilyLinkHTTPClient import FamilyLinkHTTPClient

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyManager:
    def __init__(self, api_client: FamilyLinkHTTPClient) -> None:
        """Initialize device manager."""
        self.api_client = api_client
        self._account_id: str | None = None  # Cached supervised child ID

    async def async_get_family_members(self) -> dict[str, Any]:
        """Get list of all family members.

        Returns:
                Family members data including parents and supervised children.
        """

        url = f"{BASE_URL}/families/mine/members"
        data = await self.api_client.async_request(
            "GET", url, content_type="application/json"
        )

        _LOGGER.debug(
            "✓ Fetched %s family members",
            len(data.get("members", [])),
        )
        return data

    async def async_get_supervised_child_id(self) -> str:
        """Get the user ID of the first supervised child.

        Returns:
                User ID of the supervised child.

        Raises:
                ValueError: If no supervised child is found.
        """
        if self._account_id:
            return self._account_id

        members_data = await self.async_get_family_members()

        for member in members_data.get("members", []):
            supervision_info = member.get("memberSupervisionInfo")
            if supervision_info and supervision_info.get("isSupervisedMember"):
                self._account_id = member["userId"]
                _LOGGER.info(
                    "Found supervised child: %s (ID: %s)",
                    member["profile"]["displayName"],
                    self._account_id,
                )
                return self._account_id

        raise ValueError("No supervised child found in family")

    async def async_get_all_supervised_children(self) -> list[dict[str, str]]:
        """Get all supervised children in the family.

        Returns:
                List of dictionaries with 'id' and 'name' for each supervised child.

        Raises:
                ValueError: If no supervised children are found.
        """
        members_data = await self.async_get_family_members()
        children = []

        for member in members_data.get("members", []):
            supervision_info = member.get("memberSupervisionInfo")
            if supervision_info and supervision_info.get("isSupervisedMember"):
                child_id = member["userId"]
                child_name = member.get("profile", {}).get("displayName", "Unknown")
                children.append({"id": child_id, "name": child_name})
                _LOGGER.debug(
                    "Found supervised child: %s (ID: %s)", child_name, child_id
                )

        if not children:
            raise ValueError("No supervised children found in family")

        _LOGGER.info("Found %d supervised children", len(children))
        return children
