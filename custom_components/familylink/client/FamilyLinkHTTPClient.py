from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import aiohttp
from custom_components.familylink.const import (
    LOGGER_NAME,
)
from custom_components.familylink.exceptions import (
    NetworkError,
    SessionExpiredError,
)
from homeassistant.core import HomeAssistant
from custom_components.familylink.auth.addon_client import AddonCookieClient
from homeassistant.config_entries import ConfigEntry

from custom_components.familylink.exceptions import (
    AuthenticationError,
)
import hashlib

from .const import API_KEY, ORIGIN

_LOGGER = logging.getLogger(LOGGER_NAME)


class FamilyLinkHTTPClient:
    # Maximum session age before recreating (seconds)
    # SAPISIDHASH timestamp must stay fresh for Google API authentication
    SESSION_MAX_AGE = 1800  # 30 minutes

    def __init__(self, hass: HomeAssistant, config: ConfigEntry) -> None:

        # Get auth_url from config if available (for Docker standalone mode)
        auth_url = config.data.get("auth_url")
        self.hass = hass
        self.addon_client = AddonCookieClient(hass, auth_url=auth_url)
        self._session: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()
        self._session_created_at: float = 0  # Track session age for SAPISIDHASH refresh
        self._cookies: list[dict[str, Any]] | None = None
        self._cookie_dict: dict[str, str] | None = None
        self._cookie_header: str | None = None

    def _generate_sapisidhash(self, sapisid: str, origin: str) -> str:
        """Generate SAPISIDHASH token for Google API authorization.

        Args:

        Returns:
        """
        timestamp = int(time.time())  # Unix timestamp in seconds
        to_hash = f"{timestamp} {sapisid} {origin}"
        sha1_hash = hashlib.sha1(to_hash.encode("utf-8")).hexdigest()
        sapisidhash = f"{timestamp}_{sha1_hash}"
        _LOGGER.debug(
            "Generated SAPISIDHASH with timestamp=%s, hash=%s",
            timestamp,
            sha1_hash[:16],
        )
        return sapisidhash

    def _get_cookies_dict(self) -> dict[str, str]:
        """Get cookies as a simple dict for passing to requests.

        CookieJar doesn't work properly with cross-domain cookies from Playwright,
        so we pass cookies directly in each request instead.

        When multiple cookies have the same name from different domains,
        we prioritize .google.com over regional TLDs like .google.com.au
        """
        if self._cookie_dict is None:
            self._cookie_dict = {}
            cookie_domains = {}  # Track which domain each cookie came from

            if self._cookies:
                for cookie in self._cookies:
                    cookie_name = cookie.get("name", "")
                    cookie_value = cookie.get("value", "")
                    cookie_domain = cookie.get("domain", "").lower().lstrip(".")

                    if cookie_name and cookie_value:
                        # Strip quotes from cookie values (Playwright may add them)
                        cookie_value = cookie_value.strip('"')

                        # Check if we already have this cookie from a different domain
                        if cookie_name in self._cookie_dict:
                            existing_domain = cookie_domains.get(cookie_name, "")

                            # Priority: google.com > other domains > regional TLDs
                            def domain_priority(d):
                                if d == "google.com":
                                    return 0
                                elif d.startswith("google.com.") or d.startswith(
                                    "google.co."
                                ):
                                    return 2  # Regional TLDs
                                else:
                                    return 1

                            # Only replace if new domain has higher priority (lower value)
                            if domain_priority(cookie_domain) < domain_priority(
                                existing_domain
                            ):
                                _LOGGER.debug(
                                    "Cookie '%s': replacing %s with %s (higher priority)",
                                    cookie_name,
                                    existing_domain,
                                    cookie_domain,
                                )
                                self._cookie_dict[cookie_name] = cookie_value
                                cookie_domains[cookie_name] = cookie_domain
                            else:
                                _LOGGER.debug(
                                    "Cookie '%s': keeping %s over %s",
                                    cookie_name,
                                    existing_domain,
                                    cookie_domain,
                                )
                        else:
                            self._cookie_dict[cookie_name] = cookie_value
                            cookie_domains[cookie_name] = cookie_domain

                _LOGGER.debug(
                    "Built cookie dict with %d cookies: %s",
                    len(self._cookie_dict),
                    list(self._cookie_dict.keys()),
                )
        return self._cookie_dict

    def _get_cookie_header(self) -> str:
        """Build Cookie header string manually to avoid aiohttp adding quotes.

        aiohttp automatically adds quotes around cookie values containing special chars like /,
        but Google/Playwright don't use this - they send raw values without quotes.
        """
        if self._cookie_header is None:
            cookies_dict = self._get_cookies_dict()
            # Build cookie header as: "name1=value1; name2=value2; ..."
            # No quotes around values, even if they contain /
            cookie_parts = [f"{name}={value}" for name, value in cookies_dict.items()]
            self._cookie_header = "; ".join(cookie_parts)
            _LOGGER.debug(
                "Built Cookie header with %d cookies (length: %d chars)",
                len(cookies_dict),
                len(self._cookie_header),
            )
        return self._cookie_header

    def is_authenticated(self) -> bool:
        """Check if we have valid cookies."""
        return self._cookies is not None and len(self._cookies) > 0

    async def async_authenticate(self) -> None:
        """Authenticate with Family Link."""
        # Load cookies from add-on (single round-trip; load_cookies already
        # tries API then file fallback)
        _LOGGER.debug("Loading cookies from Family Link Auth add-on")

        self._cookies = await self.addon_client.load_cookies()

        if not self._cookies:
            if getattr(self.addon_client, "last_fetch_status", None) == 403:
                raise AuthenticationError(
                    "Auth server rejected the request (403): the cookie endpoint "
                    "requires an API key. Append ?api_key=<key> to the configured "
                    "auth URL. The key is in the auth container's data directory "
                    "(./data/api_key), or set it via the API_KEY environment variable."
                )
            raise AuthenticationError(
                "No cookies found. Please use the Family Link Auth add-on to authenticate first."
            )

        _LOGGER.info("Successfully loaded %d cookies from add-on", len(self._cookies))

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create HTTP session with proper headers."""
        try:
            await asyncio.wait_for(self._session_lock.acquire(), timeout=60)
        except TimeoutError:
            _LOGGER.error(
                "Timed out waiting for session lock (60s) — possible deadlock"
            )
            raise
        try:
            # Recreate session if SAPISIDHASH timestamp is too old
            if (
                self._session is not None
                and (time.time() - self._session_created_at) > self.SESSION_MAX_AGE
            ):
                _LOGGER.debug(
                    "Session SAPISIDHASH is stale (>%ds), recreating session",
                    self.SESSION_MAX_AGE,
                )
                await self._session.close()
                self._session = None

            if self._session is None:
                # Extract SAPISID cookie for authentication
                sapisid = None
                sapisid_domain = None

                _LOGGER.debug("Creating new session with authentication")

                if self._cookies:
                    _LOGGER.debug(
                        "Processing %d cookies for SAPISID", len(self._cookies)
                    )

                    # Collect all SAPISID cookies and prioritize .google.com over regional domains
                    sapisid_candidates = []

                    for cookie in self._cookies:
                        cookie_name = cookie.get("name", "")
                        cookie_domain = cookie.get("domain", "")

                        if cookie_name == "SAPISID":
                            domain_lower = cookie_domain.lower().lstrip(".")
                            if (
                                domain_lower.startswith("google.")
                                or ".google." in domain_lower
                            ):
                                cookie_value = cookie.get("value", "").strip('"')
                                sapisid_candidates.append(
                                    {
                                        "value": cookie_value,
                                        "domain": cookie_domain,
                                        "domain_lower": domain_lower,
                                    }
                                )
                                _LOGGER.debug(
                                    "✓ Found SAPISID cookie with domain: %s",
                                    cookie_domain,
                                )
                            else:
                                _LOGGER.warning(
                                    "Found SAPISID but wrong domain: %s (expected google.* domain)",
                                    cookie_domain,
                                )

                    if sapisid_candidates:

                        def domain_priority(candidate):
                            d = candidate["domain_lower"]
                            if d == "google.com":
                                return 0
                            if d.startswith(("google.com.", "google.co.")):
                                return 2
                            return 1

                        sapisid_candidates.sort(key=domain_priority)
                        best_candidate = sapisid_candidates[0]
                        sapisid = best_candidate["value"]
                        sapisid_domain = best_candidate["domain"]

                        if len(sapisid_candidates) > 1:
                            _LOGGER.info(
                                "Found %d SAPISID cookies, using %s (prioritized over regional domains)",
                                len(sapisid_candidates),
                                sapisid_domain,
                            )
                        _LOGGER.debug(
                            "Selected SAPISID from domain: %s",
                            sapisid_domain,
                        )
                        _LOGGER.debug("SAPISID cookie found")

                if not sapisid:
                    _LOGGER.error("✗ SAPISID cookie not found in authentication data")
                    raise AuthenticationError(
                        "SAPISID cookie not found in authentication data"
                    )

                sapisidhash = self._generate_sapisidhash(sapisid, ORIGIN)
                _LOGGER.debug("Generated SAPISIDHASH for session")

                headers = {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Origin": ORIGIN,
                    "Content-Type": "application/json+protobuf",
                    "X-Goog-Api-Key": API_KEY,
                    "Authorization": f"SAPISIDHASH {sapisidhash}",
                }

                _LOGGER.debug("Session headers: Origin=%s", ORIGIN)

                self._session = aiohttp.ClientSession(
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                )
                self._session_created_at = time.time()
                _LOGGER.debug("✓ Session created successfully")

            return self._session
        finally:
            self._session_lock.release()

    async def _async_request(
        self,
        method: str,
        url: str,
        data: str | None = None,
        params: list[tuple[str, str]] | dict[str, str] | None = None,
        content_type: str = "application/json+protobuf",
        allow_404: bool = False,
    ) -> Any:
        """Internal worker to execute the HTTP request and parse the response."""

        session = await self._get_session()
        cookie_header = self._get_cookie_header()

        headers = {
            "Content-Type": content_type,
            "Cookie": cookie_header,
        }

        _LOGGER.debug("API %s: %s, data: %s, params: %s, ", method, url, data, params)

        # Use session.request to dynamically handle GET, POST, PUT, DELETE
        async with session.request(
            method,
            url,
            headers=headers,
            data=data,
            params=params,
        ) as response:
            # 1. Handle expired sessions immediately
            if response.status == 401:
                _LOGGER.warning("401 Unauthorized - Session expired for %s", url)
                raise SessionExpiredError("Session expired")

            if response.status == 404 and allow_404:
                return None

            if response.status != 200:
                response_text = await response.text()
                _LOGGER.error(
                    "API Error %s for %s: %s",
                    response.status,
                    url,
                    response_text[:500],
                )
                response.raise_for_status()

            text = await response.text()
            if not text:
                return None

            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text

    async def async_request(
        self,
        method: str,
        url: str,
        *,
        data: str | None = None,
        params: list[tuple[str, str]] | dict[str, str] | None = None,
        content_type: str = "application/json+protobuf",
        allow_404: bool = False,
    ) -> Any:
        """Centralized public helper for Family Link API HTTP requests.

        Manages authentication state and transparent session retries.
        """
        if not self.is_authenticated():
            raise AuthenticationError("Not authenticated")

        try:
            # First attempt
            return await self._async_request(
                method, url, data, params, content_type, allow_404
            )

        except (SessionExpiredError, aiohttp.ClientResponseError) as err:
            is_401 = isinstance(err, SessionExpiredError) or (
                isinstance(err, aiohttp.ClientResponseError) and err.status == 401
            )

            if not is_401:
                # Standard network errors bubble up cleanly
                status = getattr(err, "status", "unknown")
                msg = getattr(err, "message", str(err))
                raise NetworkError(f"HTTP error {status}: {msg}") from err

            _LOGGER.info("Attempting transparent session refresh and retry...")
            try:
                await self.async_refresh_session()

                # Second attempt
                return await self._async_request(
                    method, url, data, params, content_type, allow_404
                )
            except Exception as refresh_err:
                _LOGGER.error(
                    "Transparent auth refresh or retry failed: %s", refresh_err
                )
                raise AuthenticationError(
                    "Authentication failed permanently after retry."
                ) from refresh_err
        except Exception as err:
            # Don't wrap our custom domain errors in another generic error
            if isinstance(err, (NetworkError, AuthenticationError)):
                raise
            _LOGGER.error("Unexpected error fetching %s: %s", url, err)
            raise NetworkError(f"Request failed: {err}") from err

    async def async_refresh_session(self) -> None:
        """Refresh the authentication session."""
        # Clear current cookies and reload from add-on
        self._cookies = None

        # CRITICAL: Also clear cached cookie dict and header to force rebuild
        # Without this, the retry mechanism would reuse stale cached cookies
        self._cookie_dict = None
        self._cookie_header = None

        if self._session:
            await self._session.close()
            self._session = None

        await self.async_authenticate()

    async def async_cleanup(self) -> None:
        """Clean up client resources."""
        if self._session:
            try:
                await self._session.close()
            except Exception as e:  # pylint: disable=broad-except
                _LOGGER.debug("Error closing session during cleanup: %s", e)
            self._session = None
        # Clear cached cookie data
        self._cookie_dict = None
        self._cookie_header = None
