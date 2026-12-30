# Setting up WATERCryst BIOCAT in Home Assistant

This integration connects a compatible BIOCAT device to Home Assistant through
the myBIOCAT cloud. It uses the current REST API. The two legacy endpoints for
measurements and daily statistics are deliberately excluded.

**Integration version 1.0.0**. Reported device states may be delayed.
Check the physical valve before relying on a water shutoff.

## Prerequisites

- Home Assistant **2026.12.0 or later**.
- A myBIOCAT account with REST API access enabled for the device.
- The API key that belongs to that device.
- Outbound internet access from Home Assistant to
  `https://appapi.watercryst.com/v1`.
- Firmware supporting the direct API endpoints: at least **v01.03.01 for
  KLS-C/KS-C** or **v01.00.08 for LS-C**, per the WATERCryst API requirements.

Available functions additionally depend on the device model, firmware, and
enabled API permissions. A device without leak protection does not gain that
capability through this integration.

The integration requires read access to both `/v1/device` and `/v1/state`.
A key with only device access can pass discovery but cannot load the entry.
Enable additional measurement, statistics and command permissions as needed.

The water supply entity follows `mode.id` from `/v1/state`. The API reports
`WO` for closed. All other recognized modes, including self-test (`ST`),
indicate open. A missing or unrecognized mode leaves the state unknown.
The entity represents the reported supply mode, not a physical position
measurement. A microleakage test can briefly interrupt flow.

Only `mlState` determines the microleakage result. The binary sensor is on
for `leakage`, off for `success` and unknown for any other value.
Warnings and errors drive the problem sensor independently. Event 0 without
a category leaves the problem sensor unknown in normal operation.

The operating mode sensor shows self-test while the API reports `ST`.
Home Assistant waits for the next reported mode even when the expected
test duration has elapsed.

## 1. Prepare the REST API

Open the device detail view in [myBIOCAT](https://app.watercryst.com/) and
switch to the **REST API** tab. Enable or create an API access and copy the key.
Use one matching access per device.

Enter the key only in the integration's setup dialog. It does not belong in an
automation, an issue, a screenshot, or a public repository. The integration
needs no inbound network access.

## 2. Manual installation

1. Back up your Home Assistant configuration.
2. Copy the `custom_components/watercryst` folder from this package to
   `<config directory>/custom_components/watercryst`.
3. Verify the file sits directly at
   `custom_components/watercryst/manifest.json`, without an additional
   `watercryst-homeassistant` directory level.
4. Restart Home Assistant.
5. Open **Settings → Devices & services → Add integration** and search for
   **WATERCryst**.
6. Enter the API key. The device identity is discovered from the API access;
   entering a serial number manually is not required.
7. After setup, compare the online state and several measurements with
   myBIOCAT.

Add another integration configuration with the matching device access for each
additional BIOCAT device.

### Marketplace installation

An administrator can use **Add from link** with
`https://github.com/WATERCryst/watercryst-homeassistant` and select
**Integration**. Connect GitHub if prompted. Install the release, restart
Home Assistant and add WATERCryst under **Settings → Devices & services**.

## 3. Functions at a glance

| Area | Content |
|---|---|
| State | Operating mode, current event, event category, microleakage measurement state |
| Measurements | Water temperature, pressure, flow rate, last draw volume and duration |
| Consumption | Daily and lifetime water consumption |
| Alerts | Online state, problem, microleakage detected, leakage protection paused |
| Controls | Absence mode, open/close water supply, acknowledge event, self-test, microleakage measurement |
| Leak protection | Pause for 1–4320 minutes and early resume |
| History | Daily statistics through an action with response data |

**Opening the water supply also acknowledges pending warnings and errors**,
per the API. After a leakage event, reopen the water supply only after
inspecting the cause. The included notification automations never open the
valve automatically.

The pause duration number is a local preference. Changing it sends no command;
the pause button or action triggers the actual pause. The default is 60 minutes.

An accepted API command does not confirm that the valve physically moved.
Check the following device state, and the physical behavior during acceptance.

## 4. Options

By default the integration polls state every **30 seconds**, measurements every
**60 seconds**, and both consumption counters every **300 seconds**. Device
metadata refreshes every 24 hours. Daily history loads on demand and is cached
for 15 minutes.

The options allow these intervals:

| Setting | Range |
|---|---:|
| State | 30–300 seconds |
| Measurements | 60–900 seconds |
| Consumption | 300–3600 seconds |

Measurement and consumption intervals are minimum gaps; they become due at the
next status cycle. Raising the status interval to 300 seconds therefore also
limits measurement updates to that cycle. Non-multiple intervals are read at the
next matching cycle. Keep the default status interval when frequent
measurements are needed.

With the defaults, this results in about **51 regular API calls per 15
minutes**. Setup, commands, and additional queries add to that count. The API
allows at most 200 calls per 15 minutes and 10 per second per customer and
device. Other programs using the same API access share that limit, so do not
add extra REST sensors for the same values.

## 5. Using actions

Under **Developer tools → Actions**, select the matching WATERCryst
configuration. Example for a 30-minute pause:

```yaml
action: watercryst.pause_leakage_protection
data:
  config_entry_id: REPLACE_WITH_YOUR_CONFIG_ENTRY_ID
  minutes: 30
```

Query daily history:

```yaml
action: watercryst.get_daily_statistics
data:
  config_entry_id: REPLACE_WITH_YOUR_CONFIG_ENTRY_ID
response_variable: watercryst_history
```

`config_entry_id` is the integration entry ID, not the serial number or entity
ID. The selection dialog is the easiest way to pick the right entry. The history
returns `entries` with `date` and `consumption` values and
`unit_of_measurement: L`. It is not retroactively written into Home Assistant's
long-term statistics.

## 6. Dashboard and templates

Once at least one device has loaded, refresh your browser or reopen the app.
As an administrator, go to **Settings → Dashboards → Add dashboard**.
Under **Community dashboards**, choose **BIOCAT**, set a unique URL such as
`dashboard-biocat`, review the access and sidebar options, and create it.
The dashboard includes a tab for each device. You can skip this step and use
the entities on any existing dashboard instead.

The [dashboard guide](DASHBOARD.md) covers upgrades from earlier builds.

### Optional manual templates

The [examples](../examples/README.md) folder contains a dashboard built from
native cards and a YAML package for water meters and templates. The `biocat`
entity IDs used there are examples; replace them with your actual entity IDs
before importing. Language, device name, and existing registry entries can
change the resulting IDs.

For notifications, there is a
[blueprint](../blueprints/automation/watercryst/problem_or_offline.yaml). It
reports problems, offline state, and unavailable cloud data. It does not
acknowledge errors and controls neither the valve nor the leak protection.

The lifetime total is the right source for continuous water statistics. The
cloud's daily total and a local utility meter can differ around midnight: the
API's day boundary is not fully specified, while the local meter uses the Home
Assistant timezone.

## Replacing an existing development setup

With an existing WATERCryst configuration, back up first. Device
identification, the config entry, and the entity registry are preserved. The
existing sensor keys carry over; an upgrade must still be checked against real
old entries. Do not delete and recreate an existing configuration to be safe,
because registry assignments and automations may be affected. Do not run two
packages with the same domain in parallel.

## Troubleshooting

- **401 / authentication:** Check the API key and re-enter it if needed.
- **403:** Verify that the REST API access or the function is enabled.
- **400:** Check model, firmware, and support for the function.
- **429:** Reduce queries from other clients and let the time window pass.
- **Online sensor off:** The device reports as offline to the cloud.
- **Unavailable:** Home Assistant has no reliably current data; that means
  neither zero consumption nor all-clear.
- **Test fails while drawing water:** A running microleakage measurement can be
  interrupted by water use; repeat the test at a suitable time.

For support cases, state the Home Assistant and integration versions plus
model/firmware. Before sharing diagnostics, remove API keys and
customer data.

## Updating and removing

Before an update, back up, read the release notes, update the package, and
restart Home Assistant if needed. Afterwards, check that the entity IDs are
unchanged and measurements update.

To remove it, first disable related automations. Then remove the integration
entries, uninstall the package or delete its folder, and restart Home
Assistant. Remove optional templates and
blueprints separately. The physical device is not reset by any of this.
