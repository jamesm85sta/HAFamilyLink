# Google Family Link Services & Automations

This integration provides powerful native Home Assistant services to control supervised devices, manage applications, and dynamically adjust time limits and schedules.

> **🎉 V2.0 Target Resolution:** You no longer need to hunt down hidden 21-digit Google Account IDs or obscure Android package names! All services now intelligently resolve targets using standard Home Assistant device selectors (e.g., `device_id: switch.emma_phone_lock`) and accept human-readable app names (e.g., "YouTube").

---

## 📱 App Management Services

These services allow you to restrict or grant access to specific applications on your child's device.

### 1. `familylink.block_app`
Blocks one or more specific apps by their human-readable name.

**Parameters:**
- `device_id` (required): Select any Family Link entity or device belonging to the target child.
- `app_names` (required): A list of exact app names to block.

**Example:**
```yaml
service: familylink.block_app
data:
  device_id: switch.emma_phone_lock
  app_names:
    - YouTube
    - Minecraft

*   familylink.unblock\_app

*   Unblocks one or more specific apps, completely removing their restrictions.

*   **Parameters:**

*   device\_id (required): Select any Family Link entity or device belonging to the target child.

*   app\_names (required): A list of exact app names to unblock.

*   **Example:**

```yaml

*   service: familylink.unblock\_appdata: device\_id: switch.emma\_phone\_lock app\_names: - YouTube
    ```
*   familylink.service\_set\_app\_limits

*   Sets a daily time limit for specific apps. Google Family Link evaluates apps in 1 of 4 distinct states, all controlled by the minutes parameter:

*   **Blocked** (minutes: 0) - App is completely unavailable.

*   **App limit off** (minutes: -1) - App follows standard device daily limits.

*   **Set limit** (minutes: 1-1440) - App has its own specific daily time restriction.

*   **Unlimited time** (minutes: -2) - App ignores device limits entirely and is always available.

*   **Example:**

```yaml

*   \# Set TikTok to 60 minutes/dayservice: familylink.service\_set\_app\_limitsdata: device\_id: switch.emma\_phone\_lock app\_names: - TikTok minutes: 60
    ```
*   ⏰ 2. Time Management & Schedule Services

*   **💡 UI Tip:** Global limits (enabling/disabling Bedtime, School Time, and Daily Limits for the week) can now be controlled directly via the standard switch entities created by the integration (e.g., calling switch.turn\_on on switch.emma\_bedtime). The services below are explicitly for _modifying the schedules themselves_.

*   familylink.service\_set\_bedtime\_schedule

*   Update the permanent weekly bedtime schedule and wake-up times.

*   **Parameters:**

*   device\_id (required): Target device/entity.

*   enabled (required): Turn bedtime enforcement on or off for the specified days.

*   days (optional): Days to apply (1=Monday, 7=Sunday). Applies to all 7 days if omitted.

*   start\_time (optional): Bedtime start (e.g., "21:00").

*   end\_time (optional): Wake up time (e.g., "07:00").

*   apply\_today (optional): Immediately apply this as today's active window (Default: true).

*   **Example:**

```yaml

*   service: familylink.service\_set\_bedtime\_scheduledata: device\_id: switch.emma\_phone\_lock enabled: true start\_time: "21:30" end\_time: "07:00" days: \[5, 6\]
# Friday & Saturday
```

*   familylink.service\_set\_school\_time\_schedule

*   Update the permanent weekly schedule for school time mode.

*   **Parameters:**

*   device\_id (required): Target device/entity.

*   enabled (required): Turn school time on/off for the selected days.

*   days (optional): Days to apply (1=Monday, 7=Sunday). Defaults to Mon-Fri.

*   start\_time / end\_time (optional): The boundaries of the school day.

*   break\_start / break\_end (optional): An allowed break period inside school hours.

*   **Example:**

```yaml

*   service: familylink.service\_set\_school\_time\_scheduledata: device\_id: switch.emma\_phone\_lock enabled: true start\_time: "08:30" end\_time: "15:00"
    ```
*   familylink.service\_set\_daily\_limit\_schedule

*   Update the permanent daily screen time limit quota for specific days.

*   **Parameters:**

*   device\_id (required): Target device/entity.

*   enabled (required): Turn daily limits on/off.

*   days (optional): Days to apply.

*   minutes (optional): Allowed screen time in minutes.

*   **Example:**

```yaml

*   service: familylink.service\_set\_daily\_limit\_scheduledata: device\_id: switch.emma\_phone\_lock enabled: true minutes: 120 days: \[6, 7\]
    ```
*   familylink.service\_manage\_bonus\_time

*   A unified service to set, adjust, or cancel active bonus screen time for a specific device.

*   **Parameters:**

*   device\_id (required): The specific physical device.

*   action\_type (required): adjust (add/subtract), set (overwrite), or cancel (revoke bonus).

*   minutes (optional): Number of minutes to apply.

*   **Example:**

```yaml

*   service: familylink.service\_manage\_bonus\_timedata: device\_id: switch.emma\_phone\_lock action\_type: "adjust" minutes: 30
    ```
*   📍 3. Device Actions (Native Buttons)

*   Instead of dedicated services, V2.0 utilizes standard Home Assistant button entities to trigger immediate device actions:

*   **Refresh GPS Location (Force High-Accuracy Poll):**

```yaml

*   service: button.presstarget: entity\_id: button.emma\_force\_location\_refresh
    ```
*   **Ring Device (Find My Phone):**

```yaml

*   service: button.presstarget: entity\_id: button.emma\_phone\_ring
    ```
*   🤖 4. Real-World Automation Examples

*   Reward Homework Completion with Bonus Time

```yaml

*   automation: - alias: "Reward Homework Completion" trigger: - platform: state entity\_id: input\_boolean.emma\_homework\_done to: "on" action: - service: familylink.service\_manage\_bonus\_time data: device\_id: switch.emma\_phone\_lock action\_type: "adjust" minutes: 30 - service: notify.mobile\_app\_parent data: message: "Emma finished homework! Granted 30 minutes of bonus screen time."
    ```
*   Strict Nighttime App Blocking

```yaml

*   automation: - alias: "Block YouTube at night" trigger: - platform: time at: "21:00:00" action: - service: familylink.block\_app data: device\_id: switch.emma\_phone\_lock app\_names: - YouTube - TikTok
    ```
*   🔍 5. Troubleshooting: Finding Exact App Names

*   Version 2.0 uses human-readable short names (e.g., "Minecraft"). To find the exact name required by the service:

Navigate to the child and the installed app sensor. View the details and you will see a list of all installed apps. Similarly viewing the details of screentime sensors will show recently used and most used app names.