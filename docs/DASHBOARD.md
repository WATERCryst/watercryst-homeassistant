# Dashboard strategy

The dashboard is generated through Home Assistant's **official custom dashboard
strategy** interface (documentation:
<https://developers.home-assistant.io/docs/frontend/custom-ui/custom-strategy/>).
There are no snapshot copies: on every open, the strategy reads the entity and
device registries and assembles the views live.

## What the strategy generates

- **One view per device** (tab). The tab title is the device name (the
  user-renamed name takes precedence) and **no icon** is set — with several
  BIOCAT devices the tabs show plain text names instead of two water drops.
- Per device:
  - **Connection** as a tile card with `color: green` — binary sensors use no
    dedicated color for *connectivity*, so the "on" state would otherwise show
    the generic active yellow. The tile turns the icon green as soon as the
    sensor is *on* = connected.
  - **Device status**: problem, microleakage, leakage protection, water supply.
  - Operating state, measurements, water consumption, flow and daily consumption
    charts, protection settings, and the control buttons (water supply, leak
    protection, maintenance) with confirmation dialogs.
- Texts such as *Connected/Disconnected*, *Leakage detected/No leakage*, and
  *Paused/Active* come from the entity state translations of the integration
  (`translations/de|en.json`) — not from the generic device-class defaults
  (the moisture default *“dry”*).
- **Always current**: the strategy regenerates when entities or devices are
  added, removed, or renamed. Renames flow into tab titles and cards without
  recreating anything.

## Add the dashboard

1. Configure at least one WATERCryst device and wait for its entities to load.
2. Reload the browser page or reopen the companion app so the frontend loads
   the strategy. Sign in as a Home Assistant administrator.
3. Go to **Settings → Dashboards → Add dashboard**.
4. Choose **BIOCAT** in **Community dashboards**.
5. Review the title, icon and URL (for example `dashboard-biocat`). Check the
   sidebar and administrator-only settings before creating the dashboard.
   The dashboard includes controls for the water supply and leakage protection.
6. Open the dashboard and check the tab names and available controls.

The integration loads its JavaScript module while one or more WATERCryst
entries are loaded. Home Assistant manages the dashboard. You can edit its
settings or remove it in **Settings → Dashboards**. Existing dashboards
and stored Lovelace resources are never modified by the integration.

## Upgrading from a build with a setup panel

Existing dashboards with `custom:watercryst` continue to work. Keep those
dashboards. The old sidebar installer is gone. If a previous build added a
resource for `/watercryst-assets/strategy.js` (possibly with a version query),
remove only that old resource from **Settings → Dashboards → ⋮ → Resources**
or from your YAML resource list. You may need Advanced Mode to see Resources.
Restart Home Assistant after replacing the integration files, then reload
the browser. A hard refresh helps if the browser cached an earlier 1.0.0 build.

## Optional YAML configuration

If you manage dashboards in YAML, the integration loads the same module
automatically. Use this as the dashboard configuration in the dashboard file:

```yaml
strategy:
  type: custom:watercryst
```

For a fully manual layout, see [examples/dashboard.yaml](../examples/dashboard.yaml).

## Troubleshooting

- **BIOCAT is missing from the dialog.** Check that the WATERCryst entry is
  loaded, refresh the page, reopen the dialog and check the Home Assistant
  log for errors registering the strategy. Do not add a resource manually.
- **A device is missing.** Check its integration entry and enabled entities.
  Reload the dashboard once Home Assistant has finished starting.
- **Charts are empty.** Statistics charts need recorder data.
- **Removing WATERCryst.** Remove the optional dashboard if you no longer
  need it. After the last entry unloads, the module will no longer load
  on a fresh page. The saved dashboard remains but requires the strategy.
