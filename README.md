# <img src="https://brands.home-assistant.io/familylink/icon.png" alt="Google Family Link" width="30" > Google Family Link Home Assistant Integration

[![GitHub Release][releases-shield]][releases]
[![HACS][hacsbadge]][hacs]
[![License][license-shield]][license]


A Home Assistant integration for monitoring and controlling Google Family Link devices. Track screen time, manage time limits, control bedtime/school schedules, and manage time bonuses directly from Home Assistant.

![Family Link dashboard](examples/dashboard.png)

> An example Lovelace dashboard built entirely from this integration.
> The YAML and setup instructions are in [`examples/`](examples/).

## 🚨 Important Disclaimer

This integration uses unofficial, reverse-engineered Google Family Link API endpoints. **Use at your own risk**. This may violate Google's Terms of Service and could result in account suspension. This project is not affiliated with, endorsed by, or connected to Google LLC.

## 🎯 What's New

### 🎉 Version 2.0: The Stability & UI Update

V2.0 is a massive, ground-up rewrite of the integration's core engine, designed to make it much more resilient to Google's frequent API changes. More stricrly manage api calls to reduce interaction with servers and reduce the liklihood of triggering a timeout.

* **Interactive UI Controls:** We've replaced static buttons with native Home Assistant `Time` inputs and `Number` sliders. You can now dial in exact bedtime overrides or slide to adjust daily limits directly from your dashboard.
* **Increased Stability:** The engine now intelligently "shape-hunts" for data, meaning when Google updates their servers or shifts data around, the integration won't randomly break.
* **No More Hidden IDs:** You no longer need to hunt down 21-digit Google Account IDs for your automations. Services now accept standard Home Assistant entity IDs and resolve the targets automatically!
* **Optimistic UI:** Sliders and switches now update instantly on your dashboard while the command is sent to Google in the background.
* *More user-friendly** Various improvement to make the integration more user friendly.
* **Bug fixes:** numerous bug fixes related to home assistant modifications, python 3 changes and changes to googles api UUIDs.
* **Capabilities:** Increased support for chromebooks. Entities are now produced depending on the devices capabilities - NB: I have tested the device types I have access to and implemented general support but different devices *might* have different unsupported capabilites start an issue f you think this is the case.

#### ⚠️ Breaking Changes for Upgraders (v1.x to v2.0)
If you are upgrading from an older version, please note the following changes to your existing dashboards and automations:
* **"Top Apps" Consolidated:** To drastically reduce entity bloat, the 10 individual `sensor.<child>_top_app_X` entities have been removed. Your Top 10 apps are now neatly organized inside the attributes of the `sensor.<device>_dev_screen_time_*` entities.
* **Bonus Buttons Removed:** The static `+15min`, `+30min`, etc., buttons have been removed. Please update your dashboard buttons to call the unified `familylink.manage_bonus_time` service instead. Buttons can still be implemented - see example dashboard.
* **Services and Service Targets Changed:** YAML automations no longer accept raw Google Account/Device IDs. You must update your automations to target standard Home Assistant `entity_id`s (e.g., `switch.child_phone_lock`).
* **App Names:** App blocking now uses human-readable short names (e.g., "YouTube") instead of package names.

** If you are upgrading and have complex automations or a custom dashboard it is possible to achieve all previous functionality plus much more in V2.0 BUT it may require some time to make the needed changes **

## ✨ Features

### 📱 Device Control
- **Lock/Unlock Devices** - Control device access with switches in Home Assistant
- **Real-time Synchronisation** - Lock state automatically syncs with Google Family Link
- **Multi-device Support** - Manage multiple supervised devices

### ⏰ Time Management
- **Interactive Dashboards** - Use native Home Assistant `Time` and `Number` sliders to adjust today's limits instantly.
- **Bedtime/School Time/Daily Limit Control** - Enable/disable restrictions globally.
- **Set Schedules** - Modify recurring bedtime and school time schedules.
- **"Today Only" Overrides** - Adjust Bedtime, School Time, and Daily Limits for the current day without permanently altering the child's weekly schedule.
- **Time Bonuses** - Add, subtract, set exact extra time, or cancel active bonuses via dedicated services.
- **Smart Detection** - Automatically detects when a device is in a bedtime/school time window.
- **Schedule Visibility** - View bedtime and school time schedules in sensor attributes

### 📊 Screen Time Monitoring
-   **omprehensive Historical Data** - Track total screen time usage across **Today**, the **Last 7 Days**, and the **Last 30 Days**.

-   **Screen Time Remaining** - See remaining time per device (accounts for bonuses and used time).

-   **Daily Limit Tracking** - Monitor daily limit quota per device.

-   **Active Bonus Display** - See active time bonuses per device.

-   **App Breakdown** - Per-application usage breakdown and Top 10 lists stored safely in the new historical entity attributes.

### 📲 App Management
- **Installed Apps Count** - Total number of apps on supervised devices
- **Blocked Apps** - List and count of blocked/hidden apps
- **Apps with Time Limits** - Track apps with usage restrictions
- **App Details** - Package names, titles, and limit information
- **4 App States** - Block, app limit off, set limit, or unlimited time per app
### 🔔 Notifications (New!)

-   **Notification Sensor** - A basic sensor to track pending app approvals and Family Link alerts. _(Note: More interactive notification features, like approving/denying apps, are coming soon™! )
### 📍 GPS Location Tracking (Optional)
- **Device Tracker** - Track your child's location via `device_tracker` entity
- **Place Detection** - Automatically shows when child is at a saved place (Home, School, etc.)
- **Source Device** - Shows which device provided the location
- **On-Demand Refresh** - Force a fresh GPS update from the child's device
- **Privacy First** - Disabled by default, opt-in via configuration
- **⚠️ Warning** - Each location poll may notify the child's device

### 👶 Child Information
- **Profile Details** - Child's name, email, birthday, age band
- **Device Information** - Device model, name, capabilities, last activity
- **Family Members** - List of all family members with roles

## 📋 Available Entities

### Per-Child Entities

#### Device Tracker (GPS Location - Optional)
- `device_tracker.<child>` - Child's GPS location
  - **State**: `home`, `not_home`, or zone name
  - **Attributes**: `source_device`, `place_name`, `address`, `location_timestamp`, `b

#### Switches (Global Controls)
- `switch.<child>_bedtime` - Enable/disable weekly bedtime restrictions
- `switch.<child>_school_time` - Enable/disable weekly school time restrictions
- `switch.<child>_daily_limit` - Enable/disable weekly daily screen time limit
- `switch.<child>_always_allow_apps_in_down_time` - Toggle if always-allowed apps work during Bedtime
- `switch.<child>_always_allow_apps_in_school_time` - Toggle if always-allowed apps work during School Time

### Per-Device Entities

#### Interactive Controls (Overrides)
- `number.<device>_daily_limit_today` - Slider to adjust today's daily time limit.
- `time.<device>_bedtime_today_start` - Time picker for today's Bedtime start.
- `time.<device>_bedtime_today_end` - Time picker for today's Bedtime end.
- `time.<device>_school_time_today_start` - Time picker for today's School Time start.
- `time.<device>_school_time_today_end` - Time picker for today's School Time end.
- `switch.<device>_daily_limit_today` - Toggle today's daily limit enforcement on/off.
- `switch.<device>_bedtime_today` - Toggle today's bedtime enforcement on/off.
- `switch.<device>_school_time_today` - Toggle today's school time enforcement on/off.
- `switch.<device>_lock` - Master lock/unlock switch for the device.

#### Sensors & Binary Sensors
- `sensor.<device>_screen_time_remaining` - Remaining screen time in minutes
- `sensor.<device>_next_restriction` - Next upcoming restriction (bedtime/school time)
- `sensor.<device>_daily_limit` - Daily limit quota in minutes
- `sensor.<device>_active_bonus` - Active time bonus in minutes
- `binary_sensor.<device>_bedtime_active` - Currently in bedtime window
- `binary_sensor.<device>_school_time_active` - Currently in school time window
- `binary_sensor.<device>_daily_limit_reached` - Daily limit reached (true/false)


## 🏗️ Architecture

This project consists of two components that work together:

### 1. Family Link Auth Add-on (`familylink-playwright/`)
Provides secure, browser-based authentication:
- **Playwright Automation** - Headless Chromium for Google login
- **2FA Support** - Handles SMS, authenticator, and push notifications
- **Cookie Extraction** - Securely stores authentication cookies
- **Auto-refresh** - Keeps authentication fresh

### 2. Home Assistant Integration (`custom_components/familylink/`)
Provides monitoring and control:
- **Config Flow** - User-friendly setup wizard
- **API Client** - Communicates with Google Family Link API
- **Coordinator** - Manages data updates and caching
- **Entities** - Sensors, binary sensors, switches, and buttons

### Why Two Components?

Home Assistant's Docker environment restricts browser automation. The add-on runs in a separate container with Chromium and Playwright, while the integration handles data fetching and device control.

## 📦 Installation

See the detailed [Installation Guide](INSTALL.md) for step-by-step instructions.

> **📌 Note for Home Assistant Core/Container Users**
>
> If you're running Home Assistant **without Supervisor** (Core or Container installation), you'll need to run the authentication add-on as a standalone Docker container. See the [Docker Standalone Guide](DOCKER_STANDALONE.md) for detailed instructions.

### Quick Start (Home Assistant OS / Supervised)

1. **Install Family Link Auth Add-on**

[![Open your Home Assistant instance and show the add add-on repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjamesm85sta%2FHAFamilyLink)
   - Add repository to Home Assistant
   - Install and start the add-on
   - Authenticate via Web UI (open noVNC in your browser - see [Installation Guide](INSTALL.md))


2. **Install Integration**

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jamesm85sta&repository=HAFamilyLink&category=integration)
   - Via HACS (recommended) or manually
   - Configure through Home Assistant UI
   - Cookies automatically loaded from add-on

3. **Enjoy!**
   - Monitor screen time
   - Control time limits
   - Manage bonuses
   - Create automations

### Setup via UI

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for "**Family Link**" and select it
3. Configure the following options in the setup wizard:
   - **Name**: Display name for the integration (default: "Google Family Link")
   - **Enable GPS Location Tracking**: Opt-in for device location tracking (default: disabled)

#
## 🐛 Troubleshooting

### 401 Authentication Errors

**Symptoms**: Logs show "401 Unauthorized" errors

**Solutions**:
1. Verify Family Link Auth add-on is running
2. Check API is accessible: `curl http://localhost:8099/api/cookies` (or your addon IP)
3. For file fallback: Check `/share/familylink/cookies.enc` and `.key` exist
4. Restart add-on to refresh authentication
5. Reload integration in Home Assistant

### Cookies Expired

**Symptoms**: "Session expired" errors in logs

**Solution**:
1. Open add-on Web UI (port 8099)
2. Click "Démarrer l'authentification"
3. Complete Google login
4. Integration automatically picks up new cookies

## 📊 [Example Automations](SERVICES.md)


```
## 📈 Version History
- **v2.0.0** (2026-08) - Major Architecture & UI Rewrite

    Complete engine rewrite for API resilience ("shape-hunting").

    Added interactive Time and Number entities for dashboard controls.

    Deprecated legacy hardcoded bonus buttons in favor of unified manage_bonus_time service.

    Automated entity target resolution (no more Google Account IDs in YAML).

    Optimistic UI updates across all switches and sliders.

- **v1.2.10** (2026-07) - Weekly Bedtime Fix & Deprecation Cleanup

- **v1.0.0** (2026-01) - Per-App Time Limits & Multi-Child Support 🎉

- **v0.9.8** (2026-01) - Battery Level Support

- **v0.9.4** (2025-11) - GPS Location & Docker Standalone

- **v0.8.0** (2025-01) - Release Candidate
  - Time bonus management (add/cancel bonuses)
```
## The Future
1. Initial release and wider testing.
2. Now there is a robust foundation the plan is to continue to expand the features with further notification support and additional device controls.
3. If you are a native speaker, proof reading of the translations would be hugely appreciated! If you speak an unsupported language additional translation files would be hugely appreciated.

## 🤝 Contributing

Contributions are welcome! Please follow these steps:

1. Fork the repository
2. Create a feature branch
3. Make your changes with clear commit messages
4. Test thoroughly
5. Submit a pull request


### Development Setup

```bash
git clone https://github.com/jamesm85sta/HAFamilyLink.git
cd HAFamilyLink
python -m venv venv
source venv/bin/activate
pip install -r requirements-dev.txt
```

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Credits
- Developed by [jamesm85sta](https://github.com/jamesm85sta)
- Based on the work of [@noiwid](https://github.com/noiwid)
- Based on the original work by [@tducret](https://github.com/tducret/familylink) (Python package documenting Family Link API endpoints)
- Inspired by [@Vortitron's HAFamilyLink](https://github.com/Vortitron/HAFamilyLink) repository
- noVNC integration inspired by [@jnctech's fork](https://github.com/jnctech/HAFamilyLink)
- Home Assistant community for integration examples and best practices
- Reverse engineering insights from browser DevTools analysis

## 📞 Support

- [Report Issues](https://github.com/jamesm85sta/HAFamilyLink/issues)
- [Feature Requests](https://github.com/jamesm85sta/HAFamilyLink/issues/new)
- [Discussions](https://github.com/jamesm85sta/HAFamilyLink/discussions)

## ⚠️ Legal

This is an unofficial integration and is not affiliated with, endorsed by, or connected to Google LLC. All product names, logos, and brands are property of their respective owners. Use at your own risk.

[releases-shield]: https://img.shields.io/github/release/jamesm85sta/HAFamilyLink.svg?style=for-the-badge
[releases]: https://github.com/jamesm85sta/HAFamilyLink/releases
[license-shield]: https://img.shields.io/github/license/jamesm85sta/HAFamilyLink.svg?style=for-the-badge
[license]: LICENSE
[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge
[hacs]: https://github.com/hacs/integration
