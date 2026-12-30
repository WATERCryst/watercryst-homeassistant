# Optional dashboards, templates, and notifications

The integration creates its entities through the UI configuration. These files
are optional examples and do not configure API authentication or start polling.
Install them only after the integration itself works.

## Replace the example entity IDs

Every `sensor.biocat_*`, `binary_sensor.biocat_*`, `switch.biocat_*`,
`valve.biocat_*`, `number.biocat_*`, and `button.biocat_*` ID is illustrative.
Copy the actual IDs from **Settings → Devices & services → Entities** or
**Developer tools → States**. The device name, language, and existing registry
can change the generated IDs. Do not rely on replacing just the prefix; verify
the entire ID.

If the model does not provide water protection, remove those dashboard cards
and do not install examples that depend on the absent valve/protection entities.
For multiple devices, duplicate the package with distinct helper keys and
`unique_id` values.

## Dashboard

[`dashboard.yaml`](dashboard.yaml) is a complete dashboard using native cards.
Create an empty dashboard and use its raw configuration editor to paste the
file after entity substitution. It is not a single-card configuration.

The water graph uses Home Assistant's recorded changes of the lifetime total.
It can be empty until recorder statistics have accumulated. It does not display
historical points retrieved from the cloud response action.

Water opening, closing, acknowledgements, testing, and protection pauses use
explicit confirmation dialogs. These confirmations apply to these dashboard
buttons only; they are not an authorization layer around the integration's
actions. Configure Home Assistant account access appropriately.

## Template/utility meter package

1. Copy [`watercryst_package.yaml`](watercryst_package.yaml) to
   `config/packages/watercryst.yaml` after replacing entity IDs.
2. If packages are not already enabled, merge this setting into the existing
   `homeassistant:` section of `configuration.yaml`:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

3. Validate the Home Assistant configuration and reload/restart as required.
   Do not add a second `homeassistant:` key over an existing one.
4. Confirm the converted total and local meters use the expected units and
   remain unavailable when their source is unavailable.

The template's availability guard prevents the numeric fallback inside the
template from publishing a fabricated zero. Both local utility meters use the
unconverted lifetime-total source, inherit its volume unit, and count only
changes after creation. Their first cycle is incomplete, and their day/month
boundaries use Home Assistant's timezone.

`periodically_resetting: true` allows a source meter that resets on device
replacement/reinitialization. Verify reset behavior on your supported models;
do not use `net_consumption` for ordinary cumulative water usage. Leaving
`always_available: false` avoids displaying an unchanged old count as current
when its source is unavailable.

For water tracking, select one suitable lifetime-total source, either the native
liters sensor or the optional cubic-meter template. Do not add both as separate
water supplies and double-count the same consumption.

## Notification blueprint

Copy
[`problem_or_offline.yaml`](../blueprints/automation/watercryst/problem_or_offline.yaml)
to `config/blueprints/automation/watercryst/`, then reload blueprints or create an
automation from it in the UI. Once the repository is public, it can also be
imported from its actual GitHub URL.

Select the Problem and Online binary sensors for the same device. The default
action creates a persistent Home Assistant notification. To send a mobile
notification, use your existing notification action and the variables:

```yaml
action: notify.mobile_app_your_phone
data:
  title: "{{ alert_title }}"
  message: "{{ alert_message }}"
```

The mobile action name above is a placeholder for a notification service already
configured in your Home Assistant. The blueprint does not create that service.
It does not operate any device controls. It reports sustained states rather
than every repeated event. A `for` timer restarts after Home Assistant restarts
or automations reload, so this is not an independent hardware alarm system.

## Daily history in a script

The action returns its response to a script variable. Use **Developer tools →
Actions** to select the correct integration entry, then copy the generated
`config_entry_id` into your script:

```yaml
sequence:
  - action: watercryst.get_daily_statistics
    data:
      config_entry_id: REPLACE_WITH_YOUR_CONFIG_ENTRY_ID
    response_variable: biocat_history
  - action: persistent_notification.create
    data:
      title: BIOCAT daily history query
      message: >-
        Received {{ biocat_history.entries | count }} history entries in
        {{ biocat_history.unit_of_measurement }}. These entries have not been
        imported into the recorder.
```

The example displays only a count, avoiding a long notification containing
household consumption history. Use the actual response in a custom dashboard
or export only when needed. The API does not specify a selectable date range.

## Verify the examples locally

After installing the project's test requirements, run:

```bash
python examples/scripts/validate_examples.py
```

This checks the blueprint and template package against the installed Home
Assistant schemas and renders the templates with valid, missing, and unavailable
source states. The dashboard check covers YAML/native-card structure and the
open-valve confirmation; inspect actual rendering and actions in a test instance.

## References

- [Dashboard actions](https://www.home-assistant.io/dashboards/actions/)
- [Statistics graph](https://www.home-assistant.io/dashboards/statistics-graph/)
- [Packages](https://www.home-assistant.io/docs/configuration/packages/)
- [Template sensors](https://www.home-assistant.io/integrations/template/)
- [Utility meters](https://www.home-assistant.io/integrations/utility_meter/)
- [Blueprint schema](https://www.home-assistant.io/docs/blueprint/schema/)
