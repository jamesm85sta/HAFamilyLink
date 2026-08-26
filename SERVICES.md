# Google Family Link Services & Automations

This integration provides powerful native Home Assistant services to control supervised devices, manage applications, and dynamically adjust time limits and schedules.

> **🎉 V2.0 Target Resolution:** You no longer need to hunt down hidden 21-digit Google Account IDs or obscure Android package names! All services now intelligently resolve targets using standard Home Assistant device selectors (e.g., `device_id: switch.emma_phone_lock`) and accept human-readable app names (e.g., "YouTube").

---

## 📱 1. App Management Services

These services allow you to restrict or grant access to specific applications on your child's device.

### `familylink.block_app`
Blocks one or more apps by their human-readable name.

**Parameters:**
- `device_id` (required): Select any Family Link entity or device belonging to the target child.
- `app_names` (required): A list of apps names to block. The integration will resolve a clear app name. An error will be shown if the app name given is ambiguous.

**Example:**
```yaml
service: familylink.block_app
data:
  device_id: switch.emma_phone_lock
  app_names:
    - YouTube
    - Minecraft
```

### `familylink.unblock_app`
Unblocks one or more specific apps, completely removing their restrictions.

**Parameters:**
- `device_id` (required): Select any Family Link entity or device belonging to the target child.
- `app_names` (required): A list of exact app names to unblock. The integration will resolve a clear app name. An error will be shown if the app name given is ambiguous.

**Example:**
```yaml
service: familylink.unblock_app
data:
  device_id: switch.emma_phone_lock
  app_names:
    - YouTube
```

### `familylink.service_set_app_limits`
Sets a daily time limit for specific apps. Google Family Link evaluates apps in 1 of 4 distinct states, all controlled by the `minutes` parameter:

- **Blocked** (`minutes: 0`) - App is completely unavailable.
- **App limit off** (`minutes: -1`) - App follows standard device daily limits.
- **Set limit** (`minutes: 1-1440`) - App has its own specific daily time restriction.
- **Unlimited time** (`minutes: -2`) - App ignores device limits entirely and is always available.

**Example:**
```yaml
# Set TikTok to 60 minutes/day
service: familylink.service_set_app_limits
data:
  device_id: switch.emma_phone_lock
  app_names:
    - TikTok
  minutes: 60
```

---

## ⏰ 2. Time Management & Schedule Services

> **💡 UI Tip:** Global limits (enabling/disabling Bedtime, School Time, and Daily Limits for the week) can now be controlled directly via the standard switch entities created by the integration (e.g., calling `switch.turn_on` on `switch.emma_bedtime`). The services below are explicitly for *modifying the schedules themselves*.

### `familylink.set_bedtime_schedule`
Update the permanent weekly bedtime schedule and wake-up times.

**Parameters:**
- `device_id` (required): Target device/entity.
- `enabled` (required): Turn bedtime enforcement on or off for the specified days.
- `days` (optional): Days to apply (1=Monday, 7=Sunday). Applies to all 7 days if omitted.
- `start_time` (optional): Bedtime start (e.g., "21:00").
- `end_time` (optional): Wake up time (e.g., "07:00").
- `apply_today` (optional): Immediately apply this as today's active window (Default: true).

**Example:**
```yaml
service: familylink.set_bedtime_schedule
data:
  device_id: switch.emma_phone_lock
  enabled: true
  start_time: "21:30"
  end_time: "07:00"
  days: [5, 6] # Friday & Saturday
  apply_today: true
```

### `familylink.set_school_time_schedule`
Update the permanent weekly schedule for school time mode.

**Parameters:**
- `device_id` (required): Target device/entity.
- `enabled` (required): Turn school time on/off for the selected days.
- `days` (optional): Days to apply (1=Monday, 7=Sunday). Defaults to Mon-Fri.
- `start_time` / `end_time` (optional): The boundaries of the school day.
- `break_start` / `break_end` (optional): An allowed break period inside school hours.

**Example:**
```yaml
service: familylink.set_school_time_schedule
data:
  device_id: 3c9b74d6f851c206bbd9a163bfd42079
  enabled: true
  days: [1, 2, 3, 4, 5]
  start_time: "08:30"
  end_time: "15:00"
  break_start: "12:00"
  break_end: "13:00"
  apply_today: true
```

### `familylink.set_daily_limit_schedule`
Update the permanent daily screen time limit quota for specific days.

**Parameters:**
- `device_id` (required): Target device/entity.
- `enabled` (required): Turn daily limits on/off.
- `days` (optional): Days to apply.
- `minutes` (optional): Allowed screen time in minutes.

**Example:**
```yaml
service: familylink.set_daily_limit_schedule
data:
  device_id: switch.emma_phone_lock
  enabled: true
  minutes: 120
  days: [6, 7]
```

### `familylink.manage_bonus_time`
A unified service to set, adjust, or cancel active bonus screen time for a specific device.

**Parameters:**
- `device_id` (required): The specific physical device.
- `action_type` (required): `adjust` (add/subtract), `set` (overwrite), or `cancel` (revoke bonus).
- `minutes` (optional): Number of minutes to apply.

**Example:**
```yaml
service: familylink.manage_bonus_time
data:
  device_id: switch.emma_phone_lock
  action_type: "adjust"
  minutes: -10 # reduce the currently running bonus time by 10 minutes
```

---

## 📍 3. Device Actions (Native Buttons)

V2.0 utilizes standard Home Assistant button entities to trigger immediate device actions:

**Refresh GPS Location (Force High-Accuracy Poll):**
```yaml
service: button.press
target:
  entity_id: button.emma_force_location_refresh
```

**Ring Device (Find My Phone):**
```yaml
service: button.press
target:
  entity_id: button.emma_phone_ring
```

---

## 🤖 4. Real-World Automation Examples

### Reward Homework Completion with Bonus Time
```yaml
automation:
  - alias: "Reward Homework Completion"
    trigger:
      - platform: state
        entity_id: input_boolean.emma_homework_done
        to: "on"
    action:
      - service: familylink.manage_bonus_time
        data:
          device_id: switch.emma_phone_lock
          action_type: "set"
          minutes: 30
      - service: notify.mobile_app_parent
        data:
          message: "Emma finished homework! Granted 30 minutes of bonus screen time."
```

### Strict Nighttime App Blocking
```yaml
automation:
  - alias: "Block YouTube at night"
    trigger:
      - platform: time
        at: "21:00:00"
    action:
      - service: familylink.block_app
        data:
          device_id: switch.emma_phone_lock
          app_names:
            - YouTube
            - TikTok
```

## 🔍 5. Troubleshooting: Finding Exact App Names

Version 2.0 uses human-readable short names (e.g., "Minecraft"). To find the exact name required by the service:

Navigate to the child and the installed app sensor. View the details and you will see a list of all installed apps. Similarly, viewing the details of screentime sensors will show recently used and most used app names.