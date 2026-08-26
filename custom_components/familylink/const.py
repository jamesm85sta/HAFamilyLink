"""Constants for the Google Family Link integration."""

from __future__ import annotations

from typing import Final

ORIGIN: Final = "https://familylink.google.com"
API_KEY: Final = "AIzaSyAQb1gupaJhY3CXQy2xmTwJMcjmot3M2hw"
# =====================================================================
# Timeouts & Session Lifecycles
# =====================================================================
DEFAULT_REQUEST_TIMEOUT: Final = 30
SESSION_LOCK_TIMEOUT: Final = 60
SESSION_MAX_AGE: Final = 1800  # 30 minutes

# Integration constants
DOMAIN: Final = "familylink"
INTEGRATION_NAME: Final = "Google Family Link"

# Configuration
# CONF_COOKIE_FILE: Final = "cookie_file"
CONF_UPDATE_INTERVAL: Final = "update_interval"
CONF_AUTH_URL: Final = "auth_url"  # URL for Docker standalone mode
CONF_ENABLE_LOCATION_TRACKING: Final = "enable_location_tracking"
CONF_ENABLE_ADMIN_PROTECTIONS: Final = "enable_admin_protections"
# Default values
DEFAULT_UPDATE_INTERVAL: Final = 60  # seconds

# Browser settings
BROWSER_TIMEOUT: Final = 60000  # milliseconds
BROWSER_NAVIGATION_TIMEOUT: Final = 30000  # milliseconds

# Logging
LOGGER_NAME: Final = f"custom_components.{DOMAIN}"

# Service names
# App control services
SERVICE_MANAGE_BONUS_TIME: Final = "manage_bonus_time"
SERVICE_SET_BEDTIME_SCHEDULE: Final = "set_bedtime_schedule"
SERVICE_SET_DAILY_LIMIT_SCHEDULE: Final = "set_daily_limit_schedule"
SERVICE_SET_SCHOOL_TIME_SCHEDULE: Final = "set_school_time_schedule"
SERVICE_SET_APP_LIMIT: Final = "service_set_app_limits"
SERVICE_DISMISS_NOTIFICATION: Final = "service_dismiss_notification"
# Device control
DEVICE_LOCK_ACTION: Final = "lock"
DEVICE_UNLOCK_ACTION: Final = "unlock"

CHILD_BEDTIME_SCHEDULE: Final = "bedtime_schedule_state"
CHILD_SCHOOLTIME_SCHEDULE: Final = "school_time_schedule_state"
CHILD_DAILY_LIMIT_SCHEDULE: Final = "daily_limit_schedule_state"
ALWAYS_ALLOW_APPS_DOWN_TIME = "always_allow_apps_in_down_time"
ALWAYS_ALLOW_APPS_SCHOOL_TIME = "always_allow_apps_in_school_time"


SERVICE_BLOCK_APP: Final = "block_app"
SERVICE_UNBLOCK_APP: Final = "unblock_app"

DEVICE_TODAY_DL_OVERRIDE: Final = "device_today_daily_limit_override_state"
DEVICE_TODAY_BT_OVERRIDE: Final = "device_today_bed_time_override_state"
DEVICE_TODAY_ST_OVERRIDE: Final = "device_today_school_time_override_state"

DEVICE_TODAY_BT_ST_VAL_OVERRIDE: Final = "device_today_bedtime_start_override_value"
DEVICE_TODAY_BT_END_VAL_OVERRIDE: Final = "device_today_bedtime_end_override_value"
DEVICE_TODAY_ST_ST_VAL_OVERRIDE: Final = "device_today_school_time_start_override_value"
DEVICE_TODAY_ST_END_VAL_OVERRIDE: Final = "device_today_school_time_end_override_value"
