"""API client for Google Family Link integration."""

from __future__ import annotations

import logging

from .app_manager import AppUsageManager
from .device_manager import DeviceManager
from .family_manager import FamilyManager
from .notifications import NotificationManager
from .restrictions import (
    BedtimeManager,
    DailyLimitManager,
    SchoolTimeManager,
)
from .time_data_parser import TimeDataParser
from .models import HTTPClientProtocol

_LOGGER = logging.getLogger(__name__)


class FamilyLinkClient:
    """Facade class for interacting with Google Family Link API."""

    def __init__(
        self,
        http_client: HTTPClientProtocol,
        timezone: str = "UTC",
    ) -> None:
        """Initialize the Family Link client registry.

        Args:
            hass: The Home Assistant core instance (used by BaseManager for ID resolution).
            http_client: An authenticated instance of the FamilyLinkHTTPClient.
        """
        self.http_client = http_client

        # 1. Initialize core parsers and base managers
        self.time_data = TimeDataParser(http_client=self.http_client)
        self.family = FamilyManager(api_client=self.http_client)
        self.timezone = timezone
        # 2. Expose subsystem managers directly as public properties
        # This completely removes the need for pass-through boilerplate functions.
        self.devices = DeviceManager(
            http_client=self.http_client,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.apps = AppUsageManager(
            http_client=self.http_client,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.notifications = NotificationManager(
            http_client=self.http_client,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.bedtime = BedtimeManager(
            http_client=self.http_client,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.school_time = SchoolTimeManager(
            http_client=self.http_client,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )

        self.daily_limits = DailyLimitManager(
            http_client=self.http_client,
            time_parser=self.time_data,
            family_mng=self.family,
            timezone=self.timezone,
        )
