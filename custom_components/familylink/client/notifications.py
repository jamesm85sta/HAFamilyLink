"""
Manages Google Family Link notifications, activity alerts, and app approvals.

This module handles the retrieval and parsing of notification feeds, maps pending
app requests to rich Google Play Store metadata, and provides the necessary
methods to programmatically approve or deny app installations.
"""

import json
import logging
import re
from datetime import datetime, timezone

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.familylink.client import (
    base_manager,
    family_link_http_client,
    family_manager,
    time_data_parser,
)
from custom_components.familylink.client.api_cache import APICache
from custom_components.familylink.client.const import BASE_URL
from custom_components.familylink.client.models import (
    AppApprovalDetails,
    ApprovalStatus,
    FamilyNotification,
    NotificationType,
)
from custom_components.familylink.client.utils import get_short_app_name
from custom_components.familylink.const import LOGGER_NAME
from custom_components.familylink.exceptions import NetworkError

_LOGGER = logging.getLogger(LOGGER_NAME)


class NotificationManager(base_manager.BaseManager):
    """
    Manager for interacting with Family Link notifications and app approvals.

    Provides methods to fetch activity feeds, extract pending app requests,
    and submit approval or denial decisions to the Google Family Link API.
    """

    _APP_DATA_CACHE_TTL = 60

    def __init__(
        self,
        hass: HomeAssistant,
        http_client: family_link_http_client.FamilyLinkHTTPClient,
        time_parser: time_data_parser.TimeDataParser,
        family_mng: family_manager.FamilyManager,
    ):
        """Initialize the NotificationManager."""
        super().__init__(
            hass=hass,
            http_client=http_client,
            time_parser=time_parser,
            family_mng=family_mng,
        )
        self._notification_cache = APICache(
            http_client=self.http_client,
            params={
                "clientCapabilities": "CAPABILITY_TIMEZONE",
                "userTimeZone": hass.config.time_zone,  # Can be dynamically read from HA if needed
            },
            default_ttl=self._APP_DATA_CACHE_TTL,
        )

    def clear_cache(self):
        """Clear the cached API response for the notification feed."""
        url = f"{BASE_URL}/people/me/notificationElements"
        return self._notification_cache.clear(url)

    async def async_get_notifications(
        self,
        device_id: str | None = None,
        only_pending: bool = False,
        include_approval_details: bool = False,
    ) -> list[FamilyNotification]:
        """
        Fetch and parse all notifications and alerts from Family Link.

        Args:
            device_id: Optional Home Assistant device ID to
            filter notifications for a specific child.
            only_pending: If True, restricts the returned list
            to actionable pending approval requests.
            include_approval_details: If True, fetches and attaches
            rich Google Play Store metadata
            to any pending app approval requests.

        Returns:
            A list of parsed and structured FamilyNotification dataclasses.
        """
        child_id_filter = None
        if device_id:
            child_id_filter, _ = self.extract_ids_from_device(device_id, False)
        url = f"{BASE_URL}/people/me/notificationElements"
        raw_data = await self._notification_cache.get(url)

        notifications: list[FamilyNotification] = []

        if not isinstance(raw_data, list) or len(raw_data) == 0:
            return notifications

        pending_bucket = (
            raw_data[0] if len(raw_data) > 0 and isinstance(raw_data[0], list) else []
        )
        history_bucket = (
            raw_data[1] if len(raw_data) > 1 and isinstance(raw_data[1], list) else []
        )
        if only_pending:
            notification_list = pending_bucket
        else:
            notification_list = pending_bucket + history_bucket

        approval_map = None
        if include_approval_details:
            approval_map = await self.async_get_play_approvals_map()

        for item in notification_list:
            if not isinstance(item, list) or len(item) < 7:
                continue

            notification_hash = item[0]
            child_id = item[5]

            # Optional child filtering
            if child_id_filter and child_id != child_id_filter:
                continue

            # Parse Type (1 = Pending, 2 = Info)
            raw_type = item[6]
            try:
                notif_type = NotificationType(raw_type)
            except ValueError:
                notif_type = NotificationType.UNKNOWN

            if only_pending and notif_type != NotificationType.PENDING_APPROVAL:
                continue

            # Parse Timestamp (e.g. ["1786460957", 897000000])
            timestamp = dt_util.now()
            if isinstance(item[1], list) and item[1]:
                try:
                    seconds = int(item[1][0])
                    timestamp = datetime.fromtimestamp(seconds, tz=timezone.utc)
                except (ValueError, TypeError):
                    pass

            # Parse Title & Subtitle (Clean HTML)
            clean_title = (
                _clean_html(item[2][0])
                if isinstance(item[2], list) and item[2]
                else "Unknown Notification"
            )

            clean_subtitle = (
                _clean_html(item[3][0])
                if len(item) > 3 and isinstance(item[3], list) and item[3]
                else None
            )

            # Parse Icon URL
            icon_url = None
            if len(item) > 9 and isinstance(item[9], list) and item[9]:
                icon_url = item[9][0][0] if isinstance(item[9][0], list) else None

            # Parse Transaction ID for pending approvals
            transaction_id = None
            if notif_type == NotificationType.PENDING_APPROVAL and len(item) > 8:
                try:
                    # Extract from the pre-baked 'Deny' action payload
                    deny_action = item[8][0]
                    if deny_action[0] == "Deny":
                        transaction_id = deny_action[2][1][0][0]
                except (IndexError, TypeError):
                    _LOGGER.debug(
                        "Could not parse transaction ID for notification %s",
                        notification_hash,
                    )
            new_notif = FamilyNotification(
                notification_id=notification_hash,
                child_id=child_id,
                notification_type=notif_type,
                title=clean_title,
                subtitle=clean_subtitle,
                timestamp=timestamp,
                icon_url=icon_url,
                transaction_id=transaction_id,
            )

            if (
                include_approval_details
                and new_notif.notification_type == NotificationType.PENDING_APPROVAL
            ):
                new_notif.approval_details = approval_map.get(
                    new_notif.transaction_id, None
                )

            notifications.append(new_notif)
        return notifications

    async def async_get_play_approvals_map(self) -> dict[str, AppApprovalDetails]:
        """
        Fetch all Play Store approval requests and map them by transaction ID.

        Retrieves the complete Google Play Store database dump for apps requested
        by the family, including safety ratings, monetization flags, and permissions.

        Returns:
            A dictionary mapping the string transaction_id to AppApprovalDetails dataclasses.
        """
        url = f"{BASE_URL}/families/mine/playApprovals"
        try:
            raw_data = await self.http_client.async_request("GET", url)
        except NetworkError:
            return {}

        if not isinstance(raw_data, list) or len(raw_data) < 2:
            return {}

        approvals_list = raw_data[1] if isinstance(raw_data[1], list) else []
        approval_map: dict[str, AppApprovalDetails] = {}

        for item in approvals_list:
            details = parse_play_approval_entry(item)
            if details:
                approval_map[details.transaction_id] = details

        return approval_map

    async def async_process_app_request_by_name(
        self,
        app_name: str,
        approve: bool,
    ) -> bool:
        """
        Smart wrapper to approve or deny an app request using its display name.

        Searches the pending notification queue for an app matching the provided
        search term. Handles exact matching for extremely short app names (1-2 characters)
        and substring matching for longer names.

        Args:
            app_name: The title or short name of the app to act upon.
            approve: True to approve the app, False to deny it.

        Returns:
            True if the app was successfully found and the action succeeded, False otherwise.
        """
        if approve is None:
            _LOGGER.error(
                "You must specify if you wish to approve or deny this request"
            )
            return False
        search_term = app_name.lower().strip()

        if not search_term:
            _LOGGER.error("App name search term cannot be empty.")
            return False

        pending_notifs = await self.async_get_notifications(
            only_pending=True,
        )
        target_notif = None
        for notif in pending_notifs:
            short_name = get_short_app_name(notif.title).lower()
            # Exact match for tiny names (e.g. "X", "EE")
            if len(search_term) < 3:
                if search_term == short_name:
                    target_notif = notif
                    break
            # Substring match for normal apps
            else:
                if search_term in short_name:
                    target_notif = notif
                    break

        if not target_notif:
            _LOGGER.warning(
                "Could not find a pending approval request for app '%s'", app_name
            )
            return False

        # 4. We found it! Send the ugly IDs to your internal action method
        success = await self._async_answer_app_approval(
            notification_hash=target_notif.notification_id,
            transaction_id=target_notif.transaction_id,
            child_id=target_notif.child_id,
            approve=approve,
        )

        return success

    async def _async_answer_app_approval(
        self,
        notification_hash: str,
        transaction_id: str,
        child_id: str,
        approve: bool = True,
    ) -> bool:
        """
        Send a PUT request to the Google API to approve or deny a specific app.

        Args:
            notification_hash: The 128-character unique hash of the notification.
            transaction_id: The unique Google Play transaction ID for the request.
            child_id: The Google account ID of the child requesting the app.
            approve: True to approve, False to deny.

        Returns:
            True if the HTTP request was successful, False otherwise.
        """
        url = f"{BASE_URL}/people/me/notificationElements/{notification_hash}"

        # 3 = Approve, 4 = Deny
        status_code = 3 if approve else 4

        # Construct the exact payload we reverse-engineered
        payload = json.dumps(
            ["me", notification_hash, [None, [[transaction_id, child_id], status_code]]]
        )

        try:
            # Notice this is a PUT request, not a POST!
            await self.http_client.async_request("PUT", url, data=payload)
            _LOGGER.info(
                "Successfully %s app request %s",
                "approved" if approve else "denied",
                transaction_id,
            )
            self.clear_cache()
            return True
        except NetworkError:
            return False


def _clean_html(raw_text: str | None) -> str:
    """
    Strip HTML tags from Google's API response text.

    Google wraps notification strings in elements like <span>. This removes
    the markup to provide clean UI-ready strings.

    Args:
        raw_text: The raw HTML string.

    Returns:
        The cleaned plain-text string, or an empty string if None was provided.
    """
    if not raw_text:
        return ""
    return re.sub(r"<[^>]+>", "", raw_text).strip()


def parse_play_approval_entry(raw_item: list) -> AppApprovalDetails | None:
    """
    Parse a single raw JSON array from the playApprovals endpoint into a dataclass.

    Safely navigates Google's deeply nested arrays to extract app metadata,
    PEGI ratings, in-app purchase flags, store permissions, and device IDs.

    Args:
        raw_item: The raw array for a single app from the API response.

    Returns:
        An AppApprovalDetails dataclass if parsing succeeded, or None if the
        structure was invalid or missing required headers.
    """
    if not isinstance(raw_item, list) or len(raw_item) < 7:
        return None
    try:
        header = raw_item[0]  # [['3-1-pkg-timestamp', 'child_id'], status]
        transaction_id = header[0]
        child_id = header[1]
        raw_status = raw_item[1]
        try:
            status = ApprovalStatus(raw_status)
        except ValueError:
            status = ApprovalStatus.UNKNOWN

        app_meta_wrapper = raw_item[6]  # Play store metadata array
        if not isinstance(app_meta_wrapper, list) or not app_meta_wrapper:
            return None
        app_meta = app_meta_wrapper[0]
        if not isinstance(app_meta, list):
            return None

        title = app_meta[0] if len(app_meta) > 0 else "Unknown App"
        icon_url = app_meta[1] if len(app_meta) > 1 else None
        developer = app_meta[2] if len(app_meta) > 2 else "Unknown Developer"
        package_name = app_meta[3] if len(app_meta) > 3 else "unknown.package"
        category = app_meta[4] if len(app_meta) > 4 else "General"
        full_desc = (
            app_meta[8] if len(app_meta) > 8 and isinstance(app_meta[8], str) else ""
        )

        # Star Rating & Downloads
        star_rating = None
        if len(app_meta) > 9 and isinstance(app_meta[9], (int, float)):
            star_rating = float(app_meta[9])

        download_count = (
            app_meta[11]
            if len(app_meta) > 11 and isinstance(app_meta[11], str)
            else None
        )

        # Ratings & Safety
        pegi_rating = None
        pegi_reason = None
        if len(app_meta) > 13 and isinstance(app_meta[13], list):
            rating_block = app_meta[13]
            pegi_rating = rating_block[3] if len(rating_block) > 3 else None
            pegi_reason = rating_block[5] if len(rating_block) > 5 else None

        # Monetization flags
        contains_ads = False
        has_iap = False
        if len(app_meta) > 15 and isinstance(app_meta[15], list):
            flags_str = str(app_meta[15])
            contains_ads = "Contains ads" in flags_str
            has_iap = "In-app purchases" in flags_str

        # Price range (e.g. £1.69–£9.99 per item)
        price_range = (
            app_meta[18]
            if len(app_meta) > 18 and isinstance(app_meta[18], str)
            else None
        )
        # Google sometimes dumps a raw internal ID here; ignore it if it's just numbers
        if price_range and price_range.isdigit():
            price_range = None

        # Privacy Policy URL (Index 25)
        privacy_policy_url = None
        if len(app_meta) > 25 and isinstance(app_meta[25], str):
            privacy_policy_url = app_meta[25]

        # Permissions
        raw_perms = (
            app_meta[26]
            if len(app_meta) > 26 and isinstance(app_meta[26], list)
            else []
        )

        permissions = [
            {"name": p[0], "description": p[1], "icon": p[2] if len(p) > 2 else None}
            for p in raw_perms
            if isinstance(p, list) and len(p) >= 2
        ]
        # Target Device MUD ID
        device_mud_id = raw_item[10] if len(raw_item) > 10 else None

        return AppApprovalDetails(
            transaction_id=transaction_id,
            child_id=child_id,
            device_mud_id=device_mud_id,
            status=status,
            title=title,
            package_name=package_name,
            full_desc=full_desc,
            developer_name=developer,
            category=category,
            pegi_rating=pegi_rating,
            pegi_reason=pegi_reason,
            contains_ads=contains_ads,
            has_in_app_purchases=has_iap,
            iap_price_range=price_range,
            star_rating=star_rating,
            download_count=download_count,
            icon_url=icon_url,
            privacy_policy_url=privacy_policy_url,
            permissions=permissions,
        )
    except (IndexError, TypeError, ValueError):
        return None
