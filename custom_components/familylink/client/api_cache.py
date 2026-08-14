"""Pragmatic Caching class. Parameters and content type are set at time of creation
This is currently fine for all static endpoints. In the unlikely event that more
flexibility is needed in the future this may need to be reworked but most likely
YAGNI"""

import logging
import time
from collections.abc import Callable
from typing import Any

from custom_components.familylink.client import (
    family_link_http_client,
)
from custom_components.familylink.client.exceptions import NetworkError

_LOGGER = logging.getLogger(__name__)


class APICache:
    """Read-through TTL cache that executes fetches automatically and handles fallbacks."""

    def __init__(
        self,
        http_client: family_link_http_client.FamilyLinkHTTPClient,
        params: list[tuple[str, str]] | dict[str, str] | None = None,
        default_ttl: int = 60,
        content_type: str = "application/json+protobuf",
        parser: Callable[[Any], Any] | None = None,
    ):
        self.default_ttl = default_ttl
        self.http_client = http_client
        self._store: dict[str, tuple[float, Any]] = {}
        self.params = params
        self.content_type = content_type
        self.parser = parser
        self.cache = {}

    async def get(self, url: str) -> Any | None:
        """Return cached data, or execute the fetch_func if the cache is stale/empty."""
        now = time.time()
        cached = self.cache.get(url)
        raw_data = None
        if cached and now - cached[0] < self.default_ttl:
            return cached[1]
        try:
            raw_data = await self.http_client.async_request(
                "GET", url, params=self.params, content_type=self.content_type
            )
        except NetworkError as err:
            _LOGGER.warning("Data retrieval error for %s: %s", url, err)
        try:
            if raw_data is not None:
                data = self.parser(raw_data) if self.parser else raw_data
                self.cache[url] = (now, data)
                return data
        except Exception as err:
            _LOGGER.error("Failed to parse data from %s: %s", url, err, exc_info=True)

        # FALLBACK: If the network call failed (or returned empty),
        # return old cached version rather than crashing/returning None!
        if cached:
            _LOGGER.info(
                "Using expired stale cache as fallback due to network failure for  %s",
                url,
            )
            return cached[1]
        _LOGGER.warning("No app data available for %s", url)
        return None  # very last resort!

    def clear(self, url: str | None = None) -> None:
        """Clear a specific key, or the entire cache if no key is provided."""
        if url is None:
            self.cache.clear()
        elif url in self.cache:
            del self.cache[url]
