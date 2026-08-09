# Google Family Link integration for Home Assistant

This is an evolution of the [HAFamilyLink](https://github.com/noiwid/HAFamilyLink) project, introducing a major architectural overhaul focused on speed, security, and a robust "Focus Mode."

## 🚀 What's New in this Fork (HAFamilyLink-Next)

### 🎯 Focus Mode & Smart Whitelists
* **Replaces Legacy "School Mode":** The old simulated school mode has been deprecated and replaced with a persistent, intelligent Focus Mode.
* **State Snapshots:** When activated, the integration takes a silent snapshot of current app restrictions, applies a batch-processed whitelist, and seamlessly restores the original states when finished.
* **Child vs. Parent Controls:** Children can voluntarily lock their device into a timed "focus session", while Parents (Admins) can trigger an indefinite Master Switch that non-admins cannot bypass.
* **Dynamic UI Selection:** The Home Assistant Options Flow now dynamically lists installed apps by their friendly names (e.g., "Calculator"), automatically mapping your selections to Android package names under the hood.
* <span style="color:red">**WARNING:** Focus mode will cause any non-whitelisted apps to be removed from their folder. Do not use it if that is a problem!</span>

### ⚡ API & Performance Optimizations
* **Batch Processing:** App blocking and unblocking functions now process package lists in batches, sending a single HTTP payload rather than making dozens of separate API calls.
* **Centralized HTTP Wrapper:** All HTTP calls have been dried out and moved into a single `_async_request` wrapper to clean up the codebase and centralize error handling.
* **Resource Management:** Cookie handling has been updated to avoid creating unnecessary variables (falling back to `None` when unset), and logging now uses lazy formatting to improve processing speed.

### 🛡️ Security & Architecture
* **Admin-Only Protections:** A new toggleable "Admin Mode" utilizes strict `_verify_admin` role checks, ensuring kids can't use service calls or UI buttons to bypass restrictions.
* **Robust Coordinator Routing:** Service calls have been completely refactored into a dedicated `services.py`. The new `_get_coordinator_for_target` function safely parses Home Assistant's Device and Entity Registries, preventing commands from crossing wires in multi-parent households.

### 🧠 Caching & Logic Fixes
* **Smarter Caching:** Data caching has been pulled out and applied to features like bedtime toggles to make them highly reliable.
* **Logic Fixes:** Fixed a bug where school schedules incorrectly defaulted to midnight, and refactored the bedtime slot ID retrieval into an internal find function. Deep JSON parsing has also been extracted to static methods to aid debugging.

###⚠️ Upgrade Notice & Breaking Changes

If you are upgrading to this fork from the original noiwid version, your login session and core devices will migrate seamlessly. However, please note the following breaking changes:

*    **School Mode Deprecated:** The old familylink.block_device_for_school and familylink.unblock_all_apps services have been completely removed and replaced by the new Focus Mode system.

*    **Update Your Automations:** If you had automations triggering School Mode, you must update them to turn on the new switch.[child_name]_focus_mode_master entity, or trigger the button.[child_name]_start_focus_mode.