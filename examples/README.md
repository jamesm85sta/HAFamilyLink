# Example dashboard

A ready-to-use Lovelace dashboard focused entirely on the **Google Family Link**
integration — screen time, per-device limits, bedtime / school time, app blocking,
time bonuses, notification list, today only overrides and the "most used apps" list.

![Family Link demo dashboard](dashboard.png)

## How to use it

1. **Settings → Dashboards → + Add dashboard → New dashboard from scratch**, give it a name.
2. Open it → **⋮ (top-right) → Edit dashboard** → *Take control* → **⋮ → Raw configuration editor**.
3. Select everything, delete, and paste the contents of [`lovelace-dashboard.yaml`](lovelace-dashboard.yaml), then **Save**.
4. **Replace the placeholder entity IDs** with yours:
  search and replace name with your childs name
   - `sensor.name_*` → your child sensors (e.g. `sensor.john_doe_*`)
   The exact entity names come from **your** Family Link integration — check
   **Developer Tools → States** and filter on your child's name / device name.

## Required custom cards (HACS)

Install these from **HACS → Frontend** before pasting the YAML, otherwise cards render
as "Custom element doesn't exist":

| Card | HACS name |
|------|-----------|
| Button card | `custom:button-card` |
| Mushroom | `lovelace-mushroom` |
| Bubble card | `custom:bubble-card` |
| card-mod | `custom:mod-card` |
| stack-in-card | `custom:stack-in-card` |
| Simple Swipe card | `custom:simple-swipe-card` |
| ApexCharts card | `custom:apexcharts-card` |
| auto-entities | `custom:auto-entities` |

## Theme

The screenshot uses the **`ios-dark-mode-light-blue-alternative`** theme (HACS → Frontend,
*"iOS Themes"*). The view sets `theme: ios-dark-mode-light-blue-alternative` at the top — change or
remove that line to use your own theme.