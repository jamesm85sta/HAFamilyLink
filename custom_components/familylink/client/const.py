"""Constants for the Google Family Link integration."""

from typing import Final

# =====================================================================
# API & Connection Settings
# =====================================================================
BASE_URL: Final = "https://kidsmanagement-pa.clients6.google.com/kidsmanagement/v1"
ORIGIN: Final = "https://familylink.google.com"
API_KEY: Final = "AIzaSyAQb1gupaJhY3CXQy2xmTwJMcjmot3M2hw"

# =====================================================================
# API Endpoints
# =====================================================================
NOTIFICATIONS_URL: Final = f"{BASE_URL}/people/me/notificationElements"
URL_PLAY_APPROVALS: Final = f"{BASE_URL}/families/mine/playApprovals"
FAMILY_URL: Final = f"{BASE_URL}/families/mine/members"

# =====================================================================
# Cache Time-To-Live (TTL) Configurations
# =====================================================================
NOTIFICATION_CACHE_TTL: Final = 60
APP_DATA_CACHE_TTL: Final = 60  # One minute
FAMILY_CACHE_TTL: Final = 1800  # 30 minutes
WEEKLY_SCHEDULE_CACHE_TTL: Final = 60  # Seconds
APPLIED_LIMITS_CACHE_TTL: Final = 60

# =====================================================================
# Timeouts & Session Lifecycles
# =====================================================================
DEFAULT_REQUEST_TIMEOUT: Final = 30
SESSION_LOCK_TIMEOUT: Final = 60
SESSION_MAX_AGE: Final = 1800  # 30 minutes

# =====================================================================
# Location Settings
# =====================================================================
LOCATION_REFRESH_MODE_DO_NOT_REFRESH: Final = "1"
LOCATION_REFRESH_MODE_REFRESH: Final = "2"
UUID_LENGTH: Final = 36

# =====================================================================
# Raw Payload & Parsing Array Indices
# =====================================================================
DEVICE_IDX_LOCK_STATE: Final = 0
DEVICE_IDX_USED_MIN: Final = 20
DEVICE_IDX_DEVICE_ID: Final = 25

PAYLOAD_IDX_DATA: Final = 1
PAYLOAD_IDX_BONUS_TIME: Final = 13
LOCK_NODE_ACTION_IDX: Final = 2
LOCK_NODE_DEVICE_ID_IDX: Final = 3

# =====================================================================
# State & Type Flags
# =====================================================================
TYPE_BEDTIME: Final = 1
TYPE_SCHOOLTIME: Final = 2

STATE_ON: Final = 2
STATE_OFF: Final = 1

# =====================================================================
# Device Locks & Override Types
# =====================================================================
LOCK_STATE_LOCKED: Final = 1
OVERRIDE_TYPE_LOCK: Final = 1
LOCK_STATE_UNLOCKED: Final = 4

OVERRIDE_TYPE_DAILYLIMIT: Final = 8
OVERRIDE_TYPE_SCHEDULE: Final = 9
OVERRIDE_TYPE_BONUSTIME: Final = 10

KNOWN_OVERRIDES: Final = (
    OVERRIDE_TYPE_LOCK,
    OVERRIDE_TYPE_DAILYLIMIT,
    OVERRIDE_TYPE_SCHEDULE,
    OVERRIDE_TYPE_BONUSTIME,
)

TOGGLE_ALWAYS_ALLOW_DOWNTIME: Final = 1
TOGGLE_ALWAYS_ALLOW_SCHOOLTIME: Final = 2

# =====================================================================
# App Limits & Approvals
# =====================================================================
APP_LIMIT_UNLIMITED: Final = -2
APP_LIMIT_REMOVE: Final = -1

APP_STATUS_APPROVE: Final = 3
APP_STATUS_DENY: Final = 4
ACTION_STRING_DENY: Final = "Deny"

# =====================================================================
# Default Schedules & Time Boundaries
# =====================================================================
DEFAULT_BEDTIME_START: Final = (21, 0)
DEFAULT_BEDTIME_END: Final = (7, 0)
DEFAULT_SCHOOL_START: Final = (8, 30)
DEFAULT_SCHOOL_END: Final = (16, 0)

MAX_DAILY_MINUTES: Final = 1440  # 24 * 60 minutes
SCREEN_TIME_HISTORY_LIMIT_DAYS: Final = 30
SCREEN_TIME_QUERY_BUFFER_DAYS: Final = 32

# =====================================================================
# Remote Device Actions
# =====================================================================
DEVICE_RING_ACTION_CODE: Final = 2
