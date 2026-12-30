# WATERCryst BIOCAT for Home Assistant

Monitor and control a compatible WATERCryst BIOCAT through the myBIOCAT cloud
API. Use the integration to track water consumption, monitor device events
and control supported functions such as the water supply and absence mode.

**Integration version 1.0.0** · Home Assistant 2026.12.0 or later

Device states come from the cloud and may be delayed. Verify the actual
water supply at the device before relying on a shutoff. A successful command
response confirms submission only.

[Installation guide](docs/INSTALLATION.md) ·
[Dashboard strategy](docs/DASHBOARD.md)

## Optional BIOCAT dashboard

After adding a device, reload Home Assistant in your browser. As an administrator,
open **Settings → Dashboards → Add dashboard** and select **BIOCAT** under
**Community dashboards**. Choose a title, URL, sidebar visibility and access
settings, then create the dashboard. One dashboard covers all configured devices,
with a tab for each. The integration loads the strategy automatically and leaves
dashboard creation to you. No manual resources or YAML are required.

See the [dashboard guide](docs/DASHBOARD.md) for upgrades and troubleshooting.

## Requirements

- Cloud requests use [pyocat](https://pypi.org/project/pyocat/) 1.10.0. Home Assistant installs this dependency automatically.
- **Home Assistant 2026.12.0 or later.** The test workflow targets 2026.12.0, 2026.12.1 and
  2026.12.3. Development and tests require Python 3.14.2 or newer.
- A BIOCAT device and an enabled REST API access in the myBIOCAT account.
- An API key for the device. Configure each device with its own API access.
- Outbound HTTPS access to `https://appapi.watercryst.com/v1`.
- Firmware supporting the direct API: **KLS-C/KS-C v01.03.01 or newer**, or
  **LS-C v01.00.08 or newer**.
  Individual functions remain dependent on the model, firmware, and enabled API
  permissions. A device without water protection does not gain that capability
  through this integration.


<!-- ha-marketplace:exclude-start -->
## Install

[![Open the WATERCryst repository in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=WATERCryst&repository=watercryst-homeassistant&category=integration)

If WATERCryst is missing from the catalog, sign in as an administrator,
connect GitHub in the Marketplace and use **Add from link** with
`https://github.com/WATERCryst/watercryst-homeassistant`. Select **Integration**,
install the release and restart Home Assistant.

### Manual installation

1. Back up the Home Assistant configuration.
2. Copy the complete `custom_components/watercryst` directory into your Home
   Assistant configuration directory, producing
   `config/custom_components/watercryst/manifest.json`.
3. Restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → WATERCryst**.
5. Enter the API key. The integration discovers the device identity from that
   access; no manual serial-number entry is required.
6. Confirm that the reported online state and measurements match myBIOCAT.

Do not install the entire source repository into `custom_components`. Only the
`watercryst` integration directory belongs there. Templates and blueprints are
optional examples and are installed separately.

<!-- ha-marketplace:exclude-end -->

## Configuration

Open **Settings → Devices & services → Add integration → WATERCryst**.
Enter the API key for one device and repeat for each additional device.
Enable read access to `/v1/device` and `/v1/state` for every key.

The Marketplace replaces the integration's code on update. Keep personal
automations, dashboards, and templates in the Home Assistant configuration,
outside `custom_components/watercryst`.

## What the integration exposes

Home Assistant assigns the actual entity IDs using the chosen device name and
language. The keys below identify the integration's functions; examples use a
fictional `biocat` prefix that you must replace with your entity IDs.

| Platform | Functions |
|---|---|
| Sensor | Operating mode; event ID and category; microleakage measurement state; leakage protection pause end; water temperature; pressure; flow rate; today's and lifetime consumption; last draw volume and duration |
| Binary sensor | Online; current problem; microleakage detected; leakage protection paused |
| Switch | Absence mode |
| Valve | Water supply: open/close |
| Number | Local duration for the next leakage protection pause, 1–4320 minutes |
| Button | Acknowledge event; self-test; start microleakage measurement; pause leakage protection; resume leakage protection |
| Event | Device event notifications |

Water protection entities are relevant only when the device reports that
subsystem. Unsupported data does not represent zero consumption, zero pressure,
or a healthy condition. Review entities that are unavailable and the API response
before using them in automations.

### Existing sensor identifiers

The retained sensor keys are `mode_id`, `event_id`, `event_category`,
`pause_leakage_protection_until`, `ml_state`, `water_temp`, `pressure`,
`flow_rate`, `todays_consumption`, `total_consumption`,
`last_water_tap_volume`, and `last_water_tap_duration`.

Keeping these keys is necessary for continuity with the earlier Core-branch
implementation. Also keep the configuration identity, device identification,
and entity-registry entries. Do not remove and recreate entries merely to
upgrade. Verify migration on a backup before a customer rollout.

## Controls and actions

The API uses HTTP GET for commands as well as reads. These command endpoints
change the physical device. A successful response means that the command was
accepted; it does not prove that the actuator has reached the requested state.
Check subsequent device state.

| Control | Effect described by the API |
|---|---|
| Absence mode | Raises leakage detector sensitivity when enabled |
| Close water supply | Shuts off the water supply; `WO` confirms water-off mode |
| Open water supply | Restores water supply **and acknowledges pending warnings/errors** |
| Acknowledge event | Acknowledges the current warning or error |
| Self-test | Runs the device's actuator/sensor routine; approximately two minutes |
| Microleakage measurement | Temporarily shuts the supply to measure tightness; drawing water can interrupt the measurement |
| Pause leakage protection | Suspends leakage protection for 1–4320 minutes |
| Resume leakage protection | Ends the pause |

Opening the valve is an explicit user action. The provided automation blueprint
only sends notifications and never opens the valve, acknowledges an alarm, or
pauses leakage protection. Automatic reopening after a leak alarm would also
acknowledge that alarm under this API contract.

### Pause with a specified duration

Use the local duration number and the pause button in the UI, or call the action
with an explicit duration:

```yaml
action: watercryst.pause_leakage_protection
data:
  config_entry_id: REPLACE_WITH_YOUR_CONFIG_ENTRY_ID
  minutes: 30
```

Changing the duration number alone does not send a command. The device controls
the pause end; check the pause-until sensor after the command.

### Read daily consumption history

`watercryst.get_daily_statistics` returns response data for the selected config
entry. In **Developer tools → Actions**, select the integration entry and run
the action. The YAML form uses the config-entry ID, which is not the entity ID
or the device serial number:

```yaml
action: watercryst.get_daily_statistics
data:
  config_entry_id: REPLACE_WITH_YOUR_CONFIG_ENTRY_ID
response_variable: watercryst_history
```

This is an on-demand history query. It does not import historical points into
Home Assistant's recorder or rewrite existing long-term statistics..

## Polling and connectivity

Regular polling reads state and measurements through the current direct API:

| Data | Default | Configurable range |
|---|---:|---:|
| State | 30 seconds | 30–300 seconds |
| Live measurements | 60 seconds | 60–900 seconds |
| Today's and lifetime consumption | 300 seconds | 300–3600 seconds |
| Device metadata | 24 hours | Fixed |
| Daily history | On demand | Cached for 15 minutes |

Measurement and consumption intervals are minimum gaps checked on the next
status cycle. A 300-second status interval therefore also limits those reads to
at most one cycle every 300 seconds. Non-multiple intervals round up to a later
status cycle. Keep the default status interval when frequent measurements are
needed.

The normal defaults produce approximately **51 scheduled requests per 15
minutes**: 30 state requests, 15 measurement requests, and 6 consumption
requests. Setup, metadata, explicit commands, history, and recovery requests add
to that count; polling is not a reservation of upstream API allowance.

The API specification allows at most **10 requests per second** and **200
requests per 15 minutes per customer and device**. Other clients using the same
API access share that upstream allowance. Avoid REST sensors or extra scripts
that poll the same device alongside this integration.

An HTTP 429 indicates rate limiting. Repeated retries cannot restore allowance;
leave time for the server window to clear and investigate duplicate clients.
An unavailable entity indicates missing current data and must not be interpreted
as a healthy device or as a zero reading. The online binary sensor separately
reports the device's connectivity as returned by the cloud.

## Water statistics and examples

The lifetime total water sensor is the appropriate source for accumulating water
usage in Home Assistant. The daily sensor is the manufacturer's reported daily
total; its reset follows the device/cloud's day boundary, which the API does not
fully specify. The example utility meters use Home Assistant's local day/month
boundaries, so their values can differ around midnight.

- [Alternative manual YAML dashboard](examples/dashboard.yaml): status, measurements,
  consumption, and explicit controls with confirmations for consequential
  actions. No custom dashboard cards are required.
- [Template and utility meter package](examples/watercryst_package.yaml): converts
  liters to cubic meters and adds local daily/monthly meters. Availability guards
  prevent `unknown` or `unavailable` from becoming a fictitious zero.
- [Notification blueprint](blueprints/automation/watercryst/problem_or_offline.yaml):
  notifies on device problems, offline state, or unavailable cloud state.
- [Example usage](examples/README.md): installation and entity-ID replacement.

These are optional starting points. Test the templates in Developer tools before
using them in automations. Do not add a converted total and the original total
as two independent sources for the same water consumption.

## Troubleshooting

| Symptom | Check |
|---|---|
| Setup reports authentication failure | Copy the complete device API key and check that its access is enabled in myBIOCAT |
| HTTP 403 | The API endpoint/access is disabled; inspect the device's REST API settings |
| HTTP 400 for a function | Check firmware, model support, and the particular command parameters |
| Device offline | Check the device's internet connectivity and status in myBIOCAT |
| Entities unavailable but the device is online | Check Home Assistant's outbound HTTPS connection, cloud availability, and request allowance |
| Old measurements after a command | Commands are asynchronous at the device; wait for fresh state and verify physical behavior |
| Duplicate entities during migration | Stop and restore/check registry identity before deleting or recreating entries |

Download diagnostics from the integration menu when filing a bug. Inspect the
file before sharing and do not include API keys, complete callback URLs,
customer details, or raw authenticated request traces. Use the issue template
to include the Home Assistant/integration version and model/firmware.

## Development and verification

Use an isolated Python 3.14.2+ environment:

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements_test.txt
.venv/bin/python -m pytest --cov=custom_components.watercryst --cov-branch --cov-report=term-missing
.venv/bin/python examples/scripts/validate_examples.py
.venv/bin/ruff check custom_components tests examples/scripts
.venv/bin/ruff format --check custom_components tests examples/scripts
# Dashboard tests only, Node.js 24
npm ci --ignore-scripts
npm test
```

The example validator uses Home Assistant's schemas for the blueprint and
template package, renders availability guards against valid and unavailable
states, and checks the dashboard's YAML/native-card structure. It does not
replace a browser rendering check or a physical command test.

The CI definitions run the tests on the minimum and target Home Assistant
versions, validate packaging with hassfest and HACS, and check a future
pre-release on a separate weekly canary. Automated tests use controlled
responses. Verify commands and reported states on a test device after
changes to the integration, firmware or cloud service.

## Updating and removal

Back up before updating, read the release notes, update the integration, and
restart Home Assistant if requested. Verify availability, registry identity,
and at least one read after the restart. Keep older release packages for rollback.

To remove the integration, disable automations that use it, remove the
WATERCryst config entries from Devices &
services, then uninstall the integration from the Marketplace or delete its
directory and restart. Remove optional blueprints/templates separately if they
are no longer used. Removing this integration does not reset or reconfigure the
physical device.

## References and license

- [Existing WATERCryst Core branch](https://github.com/WATERCryst/homeassistant-core/tree/watercryst/sensors)
- [Marketplace integration guide](https://contributors.home-assistant.io/marketplace/guides/integrations/)
- [Custom integration testing](https://contributors.home-assistant.io/marketplace/guides/testing/)
- [Marketplace validation](https://contributors.home-assistant.io/marketplace/reference/validation/)
- [Catalog submission](https://contributors.home-assistant.io/marketplace/guides/catalog/)
- [Template integration](https://www.home-assistant.io/integrations/template/)
- [Utility Meter integration](https://www.home-assistant.io/integrations/utility_meter/)

Licensed under Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
