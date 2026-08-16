"""Constants for Google Family Link / Kids Management device capabilities."""

from typing import Final

# ---------------------------------------------------------------------------
# Locking, Schedules & Time Limits
# ---------------------------------------------------------------------------
CAPABILITY_BEDTIME: Final = "capabilityBedtime"
CAPABILITY_TODAY_ONLY_OVERRIDES: Final = "capabilityTodayOnlyOverrides"
CAPABILITY_ON_DEMAND_LOCK_DEVICE: Final = "capabilityOnDemandLockDevice"
CAPABILITY_LOCK_WITH_DEADLINE: Final = "capabilityLockWithDeadline"
CAPABILITY_UNLOCK_FOR: Final = "capabilityUnlockFor"
CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE: Final = (
    "capabilityTimeLimitUnlockUntilLockDeadline"
)
CAPABILITY_TIMEOUT: Final = "capabilityTimeout"
CAPABILITY_LOCKBOX: Final = "capabilityLockbox"
CAPABILITY_ORCHESTRATION: Final = "capabilityOrchestration"
CAPABILITY_SCHOOL_TIME_MODE: Final = "capabilitySchoolTimeMode"
CAPABILITY_DOWNTIME: Final = "capabilityDowntime"

# ---------------------------------------------------------------------------
# App Management & Restrictions
# ---------------------------------------------------------------------------
CAPABILITY_APP_USAGE_LIMIT: Final = "capabilityAppUsageLimit"
CAPABILITY_APP_ACTIVITY: Final = "capabilityAppActivity"
CAPABILITY_APP_SUSPENSION: Final = "capabilityAppSuspension"
CAPABILITY_APP_PERMISSIONS: Final = "capabilityAppPermissions"
CAPABILITY_DISABLE_APP: Final = "capabilityDisableApp"
CAPABILITY_ALWAYS_ALLOWED_APPS: Final = "capabilityAlwaysAllowedApps"
CAPABILITY_UNLIMITED_APPS_DURING_SCHEDULES: Final = (
    "capabilityUnlimitedAppsDuringSchedules"
)
CAPABILITY_REMOTE_APPS: Final = "capabilityRemoteApps"

# ---------------------------------------------------------------------------
# Hardware, OS & Policy Lockdown
# ---------------------------------------------------------------------------
CAPABILITY_DEV_OPTIONS_LOCKDOWN: Final = "capabilityDevOptionsLockdown"
CAPABILITY_INSTALL_UNKNOWN_SOURCES_LOCKDOWN: Final = (
    "capabilityInstallUnknownSourcesLockdown"
)
CAPABILITY_FACTORY_RESET_LOCKDOWN: Final = "capabilityFactoryResetLockdown"
CAPABILITY_FACTORY_RESET_PROTECTION: Final = "capabilityFactoryResetProtection"
CAPABILITY_ADD_REMOVE_USER_LOCKDOWN: Final = "capabilityAddRemoveUserLockdown"
CAPABILITY_USERMANAGER_LOCKDOWN: Final = "capabilityUsermanagerLockdown"
CAPABILITY_ALWAYS_ALLOW_CLOCK_CHANGES: Final = "capabilityAlwaysAllowClockChanges"
CAPABILITY_WIPE: Final = "capabilityWipe"
CAPABILITY_ACCOUNT_MANAGEMENT: Final = "capabilityAccountManagement"

# ---------------------------------------------------------------------------
# Location & Telephony / Communications
# ---------------------------------------------------------------------------
CAPABILITY_LOCATION_SHARING: Final = "capabilityLocationSharing"
CAPABILITY_LOCATION_ALERTS: Final = "capabilityLocationAlerts"
CAPABILITY_LOCATION_SETTINGS: Final = "capabilityLocationSettings"
CAPABILITY_LOCATION_SETTINGS_LEGACY: Final = "capabilityLocationSettingsLegacy"
CAPABILITY_VOICE: Final = "capabilityVoice"
CAPABILITY_SMS: Final = "capabilitySms"
CAPABILITY_SUPERVISED_COMMUNICATION: Final = "capabilitySupervisedCommunication"
CAPABILITY_TRUSTED_CONTACTS_SEMI_TRUSTED: Final = (
    "capabilityTrustedContactsSemiTrustedRestrictionLevel"
)

# ---------------------------------------------------------------------------
# Device Info, Safety & System Features
# ---------------------------------------------------------------------------
CAPABILITY_BATTERY_REPORTING: Final = "capabilityBatteryReporting"
CAPABILITY_RING: Final = "capabilityRing"
CAPABILITY_UPDATE_DEVICE_NAME: Final = "capabilityUpdateDeviceName"
CAPABILITY_GRAPHIC_CONTENT_DETECTION: Final = "capabilityGraphicContentDetection"
CAPABILITY_LIMITED_SUPERVISION: Final = "capabilityLimitedSupervision"
CAPABILITY_WEAR_SUPERVISION: Final = "capabilityWearSupervision"
CAPABILITY_CONTENT_FILTERS: Final = "capabilityContentFilters"
CAPABILITY_ASSISTANT_VOICE_MATCH: Final = "capabilityAssistantVoiceMatch"

# ---------------------------------------------------------------------------
# Consolidated Collections
# ---------------------------------------------------------------------------
ALL_CAPABILITIES: Final[tuple[str, ...]] = (
    # Time & Schedules
    CAPABILITY_BEDTIME,
    CAPABILITY_TODAY_ONLY_OVERRIDES,
    CAPABILITY_ON_DEMAND_LOCK_DEVICE,
    CAPABILITY_LOCK_WITH_DEADLINE,
    CAPABILITY_UNLOCK_FOR,
    CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE,
    CAPABILITY_TIMEOUT,
    CAPABILITY_LOCKBOX,
    CAPABILITY_ORCHESTRATION,
    CAPABILITY_SCHOOL_TIME_MODE,
    CAPABILITY_DOWNTIME,
    # Apps
    CAPABILITY_APP_USAGE_LIMIT,
    CAPABILITY_APP_ACTIVITY,
    CAPABILITY_APP_SUSPENSION,
    CAPABILITY_APP_PERMISSIONS,
    CAPABILITY_DISABLE_APP,
    CAPABILITY_ALWAYS_ALLOWED_APPS,
    CAPABILITY_UNLIMITED_APPS_DURING_SCHEDULES,
    CAPABILITY_REMOTE_APPS,
    # Lockdown
    CAPABILITY_DEV_OPTIONS_LOCKDOWN,
    CAPABILITY_INSTALL_UNKNOWN_SOURCES_LOCKDOWN,
    CAPABILITY_FACTORY_RESET_LOCKDOWN,
    CAPABILITY_FACTORY_RESET_PROTECTION,
    CAPABILITY_ADD_REMOVE_USER_LOCKDOWN,
    CAPABILITY_USERMANAGER_LOCKDOWN,
    CAPABILITY_ALWAYS_ALLOW_CLOCK_CHANGES,
    CAPABILITY_WIPE,
    CAPABILITY_ACCOUNT_MANAGEMENT,
    # Location & Comms
    CAPABILITY_LOCATION_SHARING,
    CAPABILITY_LOCATION_ALERTS,
    CAPABILITY_LOCATION_SETTINGS,
    CAPABILITY_LOCATION_SETTINGS_LEGACY,
    CAPABILITY_VOICE,
    CAPABILITY_SMS,
    CAPABILITY_SUPERVISED_COMMUNICATION,
    CAPABILITY_TRUSTED_CONTACTS_SEMI_TRUSTED,
    # System & Safety
    CAPABILITY_BATTERY_REPORTING,
    CAPABILITY_RING,
    CAPABILITY_UPDATE_DEVICE_NAME,
    CAPABILITY_GRAPHIC_CONTENT_DETECTION,
    CAPABILITY_LIMITED_SUPERVISION,
    CAPABILITY_WEAR_SUPERVISION,
    CAPABILITY_CONTENT_FILTERS,
    CAPABILITY_ASSISTANT_VOICE_MATCH,
)
