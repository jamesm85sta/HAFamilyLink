"""Manages Family Link family members, roles, and profile extraction."""

import logging
from datetime import date

from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.const import FAMILY_CACHE_TTL, FAMILY_URL
from custom_components.familylink.client.models import Adult, Child, Family
from custom_components.familylink.family_link_http_client import (
    FamilyLinkHTTPClient,
)

_LOGGER = logging.getLogger(__name__)


class FamilyManager:
    """Manages Family Link family members, roles, and profile extraction."""

    def __init__(self, api_client: FamilyLinkHTTPClient) -> None:
        """Initialize the family manager.

        Args:
            api_client: The HTTP client for making Google API requests.
        """
        self.api_client = api_client
        # self._account_id: str | None = None  # Cached supervised child ID
        self._family_members_cache = APICache(
            http_client=self.api_client,
            default_ttl=FAMILY_CACHE_TTL,
            content_type="application/json",
        )

    async def async_get_family_members(self) -> Family | None:
        """Fetch all family members with local TTL caching and network fallback.

        Returns:
            A dictionary containing the family members' data, or None if the
            network fails and no cache is available.
        """
        family = Family()
        url = FAMILY_URL
        data = await self._family_members_cache.get(url)
        members_data = data.get("members", [])
        if not members_data:
            return None
        adults = {}
        children = {}

        for member in members_data:
            supervision_info = member.get("memberSupervisionInfo", {})
            if supervision_info and supervision_info.get("isSupervisedMember"):
                child = _parse_child(member)
                children[child.id] = child
            else:
                adult = _parse_adult(member)
                adults[adult.id] = adult

        family.adults = adults
        family.children = children
        return family

    def clear_cache(self) -> None:
        """Forcefully clear the family members cache to allow fresh data retrieval."""
        url = FAMILY_URL
        self._family_members_cache.clear(url)


def _parse_child(member):
    child = Child()
    child.id = member.get("userId")
    child.role = member.get("role")
    profile = member.get("profile", {})
    child.name = profile.get("displayName")
    child.email = profile.get("email")
    child.first_name = profile.get("givenName")
    child.family_name = profile.get("familyName")
    child.gender = profile.get("standardGender")
    birthday_dict = profile.get("birthday", {})
    try:
        child.birthday = date(
            year=birthday_dict.get("year"),
            month=birthday_dict.get("month"),
            day=birthday_dict.get("day"),
        )
    except (TypeError, ValueError):
        _LOGGER.debug("Couldn't parse birthday.")
    child.profile_image_url = profile.get("profileImageUrl")
    return child


def _parse_adult(member):
    adult = Adult()
    adult.id = member.get("userId")
    adult.role = member.get("role")
    profile = member.get("profile", {})
    adult.name = profile.get("displayName")
    adult.email = profile.get("email")
    adult.first_name = profile.get("givenName")
    adult.family_name = profile.get("familyName")
    adult.gender = profile.get("standardGender")
    adult.profile_image_url = profile.get("profileImageUrl")
    return adult
