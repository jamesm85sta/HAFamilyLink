import logging
from typing import Any

from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.const import BASE_URL
from custom_components.familylink.client.family_link_http_client import (
    FamilyLinkHTTPClient,
)
from custom_components.familylink.const import (
    LOGGER_NAME,
)

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyManager:
    """Manages Family Link family members, roles, and profile extraction."""

    _FAMILY_CACHE_TTL = 1800  # half an hour

    def __init__(self, api_client: FamilyLinkHTTPClient) -> None:
        """Initialize the family manager.

        Args:
            api_client: The HTTP client for making Google API requests.
        """
        self.api_client = api_client
        # self._account_id: str | None = None  # Cached supervised child ID
        self._family_members_cache = APICache(
            http_client=self.api_client,
            default_ttl=self._FAMILY_CACHE_TTL,
            content_type="application/json",
        )

    async def async_get_family_members(self) -> dict[str, Any] | None:
        """Fetch all family members with local TTL caching and network fallback.

        Returns:
            A dictionary containing the family members' data, or None if the
            network fails and no cache is available.
        """
        url = f"{BASE_URL}/families/mine/members"
        return await self._family_members_cache.get(url)

    def clear_cache(self) -> None:
        """Forcefully clear the family members cache to allow fresh data retrieval."""
        url = f"{BASE_URL}/families/mine/members"
        self._family_members_cache.clear(url)

    # DEPRECATED: do not do this. Get all children and deal with it! taking a random child is bad!
    async def async_get_supervised_child_id(self) -> str:
        """Get the user ID of the first supervised child.

        Returns:
                User ID of the supervised child.

        Raises:
                ValueError: If no supervised child is found.
        """
        members_data = await self.async_get_family_members()

        for member in members_data.get("members", []):
            supervision_info = member.get("memberSupervisionInfo")
            if supervision_info and supervision_info.get("isSupervisedMember"):
                # self._account_id = member["userId"]
                _LOGGER.info(
                    "Found supervised child: %s (ID: %s)",
                    member["profile"]["displayName"],
                    member["userId"],
                )
                return member["userId"]

        raise ValueError("No supervised child found in family")

    ###############################################

    async def async_get_all_supervised_children(self) -> list[dict[str, str]]:
        """Retrieve a list of all supervised children in the family group.

        Returns:
            A list of dictionaries, each containing the 'id' and 'name' of a supervised child.

        Raises:
            ValueError: If no supervised children are found in the family group.
        """
        members_data = await self.async_get_family_members()
        _LOGGER.debug("family_data %s", members_data)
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

    async def async_get_child_details(self, account_id: str) -> dict[str, Any] | None:
        """Extract full profile attributes for a specific supervised child.

        Args:
            account_id: The Google account ID of the target child.

        Returns:
            A dictionary mapping profile attributes (id, name, email, birthday,
            image_url) or None if the child is not found or not supervised.
        """
        members_data = await self.async_get_family_members()
        if not members_data:
            return None

        for member in members_data.get("members", []):
            if member.get("userId") == account_id and member.get(
                "memberSupervisionInfo", {}
            ).get("isSupervisedMember"):
                profile = member.get("profile", {})
                return {
                    "id": member.get("userId"),
                    "name": profile.get("displayName"),
                    "given_name": profile.get("givenName"),
                    "family_name": profile.get("familyName"),
                    "email": profile.get("email"),
                    "image_url": profile.get("profileImageUrl"),
                    "birthday": profile.get("birthday"),
                }
        return None

    async def async_is_valid_child(self, account_id: str) -> bool:
        """Quickly verify if a given account ID belongs to a valid, supervised child.

        Args:
            account_id: The Google account ID to check.

        Returns:
            True if the account ID belongs to a supervised child, False otherwise.
        """
        try:
            children = await self.async_get_all_supervised_children()
            return any(child["id"] == account_id for child in children)
        except ValueError:
            return False

    async def async_get_parents(self) -> list[dict[str, str]]:
        """Extract a list of un-supervised family members (parents/managers).

        Returns:
            A list of dictionaries containing 'id', 'name', and 'email' for
            each parent or family manager.
        """
        members_data = await self.async_get_family_members()
        if not members_data:
            return []

        parents = []
        for member in members_data.get("members", []):
            if member.get("role") == "headOfHousehold" or not member.get(
                "memberSupervisionInfo", {}
            ).get("isSupervisedMember"):
                profile = member.get("profile", {})
                parents.append(
                    {
                        "id": member.get("userId"),
                        "name": profile.get("displayName"),
                        "email": profile.get("email"),
                    }
                )
        return parents
