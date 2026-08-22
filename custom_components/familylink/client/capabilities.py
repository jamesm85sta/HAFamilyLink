"""Constants and capability descriptions for Google Family Link / Kids Management devices."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final
# ===========================================================================
# Locking, Schedules & Time Overrides
# ===========================================================================

# 7-day recurring bedtime policy configuration.
CAPABILITY_BEDTIME: Final = "capabilityBedtime"

# Ephemeral single-day schedule overrides (Android-only). Allows adjusting today's
# bedtime or daily limit without mutating the recurring weekly schedule.
CAPABILITY_TODAY_ONLY_OVERRIDES: Final = "capabilityTodayOnlyOverrides"

# Remote instant device lock / unlock toggle.
CAPABILITY_ON_DEMAND_LOCK_DEVICE: Final = "capabilityOnDemandLockDevice"

# Enforces a device lock starting at a future deadline timestamp.
CAPABILITY_LOCK_WITH_DEADLINE: Final = "capabilityLockWithDeadline"

# Relative duration bonus time grant (e.g., "unlock for 30 minutes").
# Managed locally via countdown timers in Google Play Services (Android-only).
CAPABILITY_UNLOCK_FOR: Final = "capabilityUnlockFor"

# Absolute epoch timestamp bonus time grant
# Used by ChromeOS where the policy engine evaluates wall-clock boundaries.
CAPABILITY_TIME_LIMIT_UNLOCK_UNTIL_LOCK_DEADLINE: Final = (
    "capabilityTimeLimitUnlockUntilLockDeadline"
)

# Screen-off / inactivity sleep timeout policy enforcement.
CAPABILITY_TIMEOUT: Final = "capabilityTimeout"

# Google's Android full-screen lock overlay engine. Intercepts touch inputs,
# system gestures, notifications, and navigation bars when time expires.
CAPABILITY_LOCKBOX: Final = "capabilityLockbox"

# Multi-policy conflict evaluation engine (Android-only). Resolves priority
# when competing rules overlap (e.g., Bedtime vs. School Time vs. Bonus Time).
CAPABILITY_ORCHESTRATION: Final = "capabilityOrchestration"

# Dedicated lockdown mode for school hours (restricts apps and communications).
CAPABILITY_SCHOOL_TIME_MODE: Final = "capabilitySchoolTimeMode"

# ===========================================================================
# App Management & Restrictions
# ===========================================================================

# Per-package daily usage duration limits (e.g., 30 mins max on YouTube).
CAPABILITY_APP_USAGE_LIMIT: Final = "capabilityAppUsageLimit"

# Ingesting and reporting foreground app usage sessions and screen time metrics.
CAPABILITY_APP_ACTIVITY: Final = "capabilityAppActivity"

# Deep package suspension (Android 11+). Greys out app icons and freezes
# background execution entirely rather than just overlaying a lock screen.
CAPABILITY_APP_SUSPENSION: Final = "capabilityAppSuspension"

# Remote management of runtime permissions (Camera, Mic, Location) per app.
CAPABILITY_APP_PERMISSIONS: Final = "capabilityAppPermissions"

# Complete blocking / hiding of an app package from the launcher.
CAPABILITY_DISABLE_APP: Final = "capabilityDisableApp"

# Whitelisting apps to remain accessible after daily screen time is exhausted.
CAPABILITY_ALWAYS_ALLOWED_APPS: Final = "capabilityAlwaysAllowedApps"

# Whitelisting specific apps to remain usable even during Bedtime or School Time.
CAPABILITY_UNLIMITED_APPS_DURING_SCHEDULES: Final = (
    "capabilityUnlimitedAppsDuringSchedules"
)

# Remote catalog synchronization and approval/pushing of app installations.
CAPABILITY_REMOTE_APPS: Final = "capabilityRemoteApps"


# ===========================================================================
# Hardware, OS & Policy Lockdown
# ===========================================================================

# Blocks enabling Android Developer Options and USB debugging (ADB).
CAPABILITY_DEV_OPTIONS_LOCKDOWN: Final = "capabilityDevOptionsLockdown"

# Prevents side-loading APKs from unknown sources outside Google Play.
CAPABILITY_INSTALL_UNKNOWN_SOURCES_LOCKDOWN: Final = (
    "capabilityInstallUnknownSourcesLockdown"
)

# Prevents triggering a factory reset from within the OS Settings menu.
CAPABILITY_FACTORY_RESET_LOCKDOWN: Final = "capabilityFactoryResetLockdown"

# ?? Google play services prevents resetting up device after an unauthorised wipe.
CAPABILITY_FACTORY_RESET_PROTECTION: Final = "capabilityFactoryResetProtection"

# Blocks adding secondary user profiles or entering Guest Mode.
CAPABILITY_ADD_REMOVE_USER_LOCKDOWN: Final = "capabilityAddRemoveUserLockdown"

# Android UserManager framework lockdown (disables user profile switching).
CAPABILITY_USERMANAGER_LOCKDOWN: Final = "capabilityUsermanagerLockdown"

# Blocks changing the system date/time to prevent bypassing daily limits.
CAPABILITY_ALWAYS_ALLOW_CLOCK_CHANGES: Final = "capabilityAlwaysAllowClockChanges"

# Remote factory reset available.
CAPABILITY_WIPE: Final = "capabilityWipe"

# Restricts adding or removing Google accounts on the device.
CAPABILITY_ACCOUNT_MANAGEMENT: Final = "capabilityAccountManagement"


# ===========================================================================
# Location & Communications
# ===========================================================================

# Real-time GPS coordinate sync and location history reporting.
CAPABILITY_LOCATION_SHARING: Final = "capabilityLocationSharing"

# Geofence boundary enter/exit notifications (e.g., Arrived at School).
CAPABILITY_LOCATION_ALERTS: Final = "capabilityLocationAlerts"

# Control of high-accuracy Fused Location Provider and GNSS hardware toggles.
CAPABILITY_LOCATION_SETTINGS: Final = "capabilityLocationSettings"

# Legacy coarse cell/Wi-Fi triangulation location endpoints.
CAPABILITY_LOCATION_SETTINGS_LEGACY: Final = "capabilityLocationSettingsLegacy"

# Dialer and voice call restriction management.
CAPABILITY_VOICE: Final = "capabilityVoice"

# SMS text messaging restriction and logging management.
CAPABILITY_SMS: Final = "capabilitySms"

# Restricts dialer and messaging apps to communicate only with approved contacts.
CAPABILITY_SUPERVISED_COMMUNICATION: Final = "capabilitySupervisedCommunication"

# Granular 3-tier contact trust policies:
# - Fully Trusted: All contacts allowed
# - Semi-Trusted: Allow approved contacts and from select groups.
# - Untrusted: Only Approved contacts.
CAPABILITY_TRUSTED_CONTACTS_SEMI_TRUSTED: Final = (
    "capabilityTrustedContactsSemiTrustedRestrictionLevel"
)


# ===========================================================================
# Device Info, Safety & System Features
# ===========================================================================

# Remote battery level percentage and charging state synchronization.
CAPABILITY_BATTERY_REPORTING: Final = "capabilityBatteryReporting"

# Remote "Find My Device" audible alarm trigger.
CAPABILITY_RING: Final = "capabilityRing"

# Customizing the friendly device display name in the Family Link dashboard.
CAPABILITY_UPDATE_DEVICE_NAME: Final = "capabilityUpdateDeviceName"

# On-device machine learning detection for sensitive/nudity content in Messages.
CAPABILITY_GRAPHIC_CONTENT_DETECTION: Final = "capabilityGraphicContentDetection"

# Partial supervision mode active when a child reaches the age of consent (13+)
# and opts to maintain supervision, restricting certain invasive parent controls.
CAPABILITY_LIMITED_SUPERVISION: Final = "capabilityLimitedSupervision"

# ===========================================================================
# Consolidated Collections
# ===========================================================================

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
)


def requires_capabilities(*capabilities: str, match_any: bool = False):
    """Decorator to declare required capabilities on an API manager method."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        func.__required_capabilities__ = list(capabilities)
        func.__match_any__ = match_any
        return func

    return decorator


def get_required_capabilities(action: Callable[..., Any]) -> tuple[list[str], bool]:
    """Retrieve (required_capabilities, match_any) metadata from a function."""
    req_caps = getattr(action, "__required_capabilities__", [])
    match_any = getattr(action, "__match_any__", False)
    return req_caps, match_any


def is_action_supported(
    device_capabilities: list[str] | set[str], action: Callable[..., Any]
) -> bool:
    """Check if a capability set satisfies an action's requirements."""
    req_caps, match_any = get_required_capabilities(action)
    if not req_caps:
        return True

    dev_set = (
        set(device_capabilities)
        if isinstance(device_capabilities, (list, tuple))
        else device_capabilities
    )

    if match_any:
        return bool(dev_set.intersection(req_caps))
    return set(req_caps).issubset(dev_set)
