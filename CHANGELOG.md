# Changelog

## 1.0.0

- Configure one or more BIOCAT devices through the Home Assistant interface.
- Monitor operating mode, connectivity, alerts, measurements and consumption.
- Control the water supply, absence mode and timed leakage protection pause
  on compatible devices. Start tests and acknowledge events explicitly.
- Add BIOCAT from Home Assistant’s native Community dashboards dialog. The
  integration loads the strategy automatically and adds no setup sidebar panel.
- Use German or English entity translations.
- Fetch daily statistics on demand. The integration uses pyocat 1.10.0
  and requires Home Assistant 2026.12.0 or later.

### State reporting

The integration displays the latest cloud state. Updates after valve commands,
microleakage measurements and self-tests can be delayed. Check device status
locally when confirmation matters. Home Assistant never retries commands
automatically. Opening the water supply also acknowledges pending warnings
and errors.
