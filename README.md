# Rointe Heaters

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/JYewman/rointe_integration?style=flat-square)](https://github.com/JYewman/rointe_integration/releases)
[![GitHub Issues](https://img.shields.io/github/issues/JYewman/rointe_integration?style=flat-square)](https://github.com/JYewman/rointe_integration/issues)

Home Assistant integration for Rointe electric radiators. Control your Rointe heating devices directly from Home Assistant with full climate entity support.

## How It Works

This integration connects to Rointe's cloud infrastructure to control your radiators. It supports two different API backends depending on your device generation.

### Architecture

```
Home Assistant  ←→  Rointe Integration  ←→  Rointe Cloud  ←→  Your Radiators
                         │
                         ├── Nexa API (WebSocket)
                         │   └── Real-time state updates via Firebase
                         │
                         └── Legacy API (REST)
                             └── Polling-based updates
```

### Nexa Platform (Newer Devices)

The Nexa platform uses Firebase Realtime Database for device state synchronisation:

1. **Authentication** - The integration authenticates with Rointe's servers using your account credentials
2. **WebSocket Connection** - Establishes a persistent WebSocket connection to Firebase for real-time updates
3. **State Synchronisation** - Device states (temperature, power, schedules) are synced automatically when they change
4. **Command Dispatch** - When you adjust settings in Home Assistant, commands are sent to Firebase which pushes them to your devices

**Schedule-Aware Temperature Display**: In AUTO mode, the target temperature is the comfort, eco or frost protection temperature of the level the device runs at. Most devices report that level, including when a room programme in the Nexa app drives them. Devices that do not report it (such as V3 radiators) follow their own schedule for the time of day.

### Legacy Platform (Older Devices)

The Legacy platform uses traditional REST API polling:

1. **Authentication** - OAuth-style authentication with Rointe's servers
2. **Polling** - Device states are fetched every 15 seconds
3. **Commands** - Settings changes are sent via REST API calls

### Data Flow

| Direction | Nexa | Legacy |
|-----------|------|--------|
| State updates | Real-time (WebSocket), with a 60s refresh for energy | Polling (15s) |
| Commands | Instant | Instant |
| Schedule data | Synced from device | Synced from device |

### What Each Device Reports

Rointe firmware fills in some fields with fixed placeholders, so the integration only offers a reading on the devices known to report it:

| Device | Heating state | Surface temperature | Floor temperature | User mode |
|--------|---------------|---------------------|-------------------|-----------|
| D-Series Radiator (V2) | Yes | No | No | Yes |
| Radiator V3 | No | Yes | No | No |
| Towel Rail (V2) | Yes | No | No | Yes |
| Thermostat (CT2) | Yes | No | Yes | Yes |

**Heating state** comes from the device's `status_warming` field: the climate action shows heating while the element is on, idle while the device holds its temperature, and off while it is switched off. A boost always shows as heating. V3 radiators vary their output continuously and report the same value whenever they are not boosting, so their climate action is not shown and their Heating, Heating Status and Effective Power entities are not created. Their Surface Temperature shows how hard they are working.

**Thermostats with a floor probe** regulate on the floor temperature only in manual (Heat) mode with the floor probe selected. In automatic mode they regulate on the air temperature and use the Floor Temperature Limit to stop the floor overheating. The climate entity's current temperature follows the probe the thermostat is regulating on.

Devices not listed above get the entities every device has, without these readings, until they have been checked. The device diagnostics show which profile a device uses.

## Supported Devices

- Series-D Radiators
- Belize and Olympia Radiators (Nexa)
- Series-D Towel Rails
- Oval Towels (Nexa)
- Thermostats (CT2)
- V3 Radiators, with the readings their firmware reports (see [What Each Device Reports](#what-each-device-reports))

## Features

- **Climate Control** - Set target temperatures, switch between heating modes
- **Presets** - Hold the Eco, Comfort or Frost Protection temperature, or Boost for an hour
- **Temperature Sensors** - Monitor current room temperature from each device
- **Energy Monitoring** - Track each device's energy use for the Energy Dashboard
- **Firmware Updates** - Get notified when device firmware updates are available
- **Schedule Support** - Works with the device's built-in scheduling system

## Installation

### HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=JYewman&repository=rointe_integration&category=integration)

1. Click the button above, or manually:
   1. Open HACS in Home Assistant
   2. Click the three dots in the top right corner
   3. Select **Custom repositories**
   4. Add the repository URL: `https://github.com/JYewman/rointe_integration`
   5. Select **Integration** as the category
   6. Click **Add**
2. Search for "Rointe" in HACS and install it
3. Restart Home Assistant

### Manual Installation

1. Download the [latest release](https://github.com/JYewman/rointe_integration/releases)
2. Extract the `custom_components/rointe` folder to your Home Assistant `config/custom_components/` directory
3. Restart Home Assistant

## Configuration

### Adding the Integration

1. Go to **Settings** → **Devices & Services**
2. Click **Add Integration**
3. Search for **Rointe Heaters**
4. Follow the configuration steps:
   - Enter your Rointe account email
   - Enter your Rointe account password
   - Select your API type (Nexa or Legacy)

If you later change your Rointe password, Home Assistant shows the integration as needing attention under **Settings** → **Devices & Services**. Choose **Reconfigure** and enter the new password. A network or cloud outage does not ask for the password; the integration keeps retrying instead.

### API Types

| API Type | Description |
|----------|-------------|
| **Nexa** | For newer Rointe devices using the Nexa platform. Uses WebSocket for real-time updates. |
| **Legacy** | For older Rointe devices using the original REST API. |

If you're unsure which to use, try Nexa first. If your devices don't appear, reconfigure with Legacy.

## Entities

On the device page, **Configuration** contains settings such as the comfort,
eco and frost protection temperatures, temperature limits, and control locks.
**Diagnostic** contains readings such as connectivity, heating status and
Wi-Fi signal.

The separate target temperature, heating, heating status, lock status,
effective power, nominal power, Wi-Fi signal and firmware version entities are
disabled when first registered. Enable them
from the entity settings if you need them for a dashboard or automation.

### Climate

| Entity | Description |
|--------|-------------|
| `climate.{device_name}` | Main climate control entity |

**Supported Features:**

- Set target temperature (holds it in manual mode)
- Switch HVAC modes: Auto (follow the schedule), Heat (manual) and Off
- Select presets: Eco, Comfort and Ice (frost protection) hold that level's temperature in manual mode; Boost runs the device at its maximum for an hour (on devices that support it)

Any other setting ends a running boost.

### Sensors

| Entity | Description |
|--------|-------------|
| Current Temperature | Air temperature at the device |
| Target Temperature | Temperature the device is heating to; unknown while off |
| Energy | Energy used this month (kWh) |
| Floor Temperature | Floor probe reading (thermostats) |
| Surface Temperature | Radiator surface reading (V3 radiators) |
| Effective Power | Rated power while the element is on, otherwise 0 (W) |
| Nominal Power | Rated power (W) |
| Heating Status | Off, idle, maintaining or heating |
| Schedule Status | Level the schedule runs at in Auto mode |
| WiFi Signal | Wi-Fi signal strength |
| Boost End | When a running boost ends |
| Firmware Version | Installed firmware |

### Binary Sensors

| Entity | Description |
|--------|-------------|
| Heating | On while the element is on |
| Boost | On while a boost runs |
| Window Open | On while window detection sees an open window |
| Connected | Whether the device is online |
| Local Controls Locked / Remote Controls Locked | Lock status |
| Pilot Wire Mode | Whether pilot wire control is active (if reported) |

### Switches

| Entity | Description |
|--------|-------------|
| Window Detection | Turn open window detection on or off |
| Silence Mode | Turn silence mode on or off (V3 radiators) |
| Surface Temperature Limit | Stop the radiator surface going above the limit (V3 radiators) |
| Lock Local Controls / Lock Remote Controls | Lock the device's buttons or the app |
| Presence Detection | Turn presence detection on or off (if reported) |
| Do Not Disturb | Turn do not disturb on or off |
| Frost Protection | Turn frost protection on or off |
| User Mode | Cap the setpoints between the user mode limits |

### Numbers

| Entity | Description |
|--------|-------------|
| Comfort / Eco / Frost Protection Temperature | Temperature of each level |
| User Mode Maximum / Minimum Setpoint | Setpoint limits while user mode is on |
| Floor Temperature Limit | Highest floor temperature in automatic mode (thermostats) |
| Surface Temperature Limit | Highest surface temperature, 40–90 °C, while the limit is on (V3 radiators) |

Switches and numbers can only be changed on Nexa accounts.

### Update

| Entity | Description |
|--------|-------------|
| Update Available | Firmware update availability (Legacy accounts, whose cloud publishes a firmware catalogue) |

## Services

All services target Rointe climate entities.

### `rointe.activate_boost`

Run the device at its maximum for a while. The device returns to its previous mode, including its schedule, when the boost ends.

| Parameter | Required | Description |
|-----------|----------|-------------|
| `duration` | Yes | Minutes, 5 to 240 (default 60) |
| `temperature` | No | Temperature during the boost, 15 to 30 °C (default: the user mode maximum, or 30) |

### `rointe.deactivate_boost`

End a running boost.

### `rointe.set_schedule`

Set the weekly schedule.

| Parameter | Required | Description |
|-----------|----------|-------------|
| `schedule` | Yes | Days `0` (Monday) to `6` (Sunday), each a 24-character string with one level per hour: `C` comfort, `E` eco, `O` frost protection |

## Energy Dashboard

The integration provides energy sensors compatible with Home Assistant's Energy Dashboard.

To add your radiators to the Energy Dashboard:

1. Go to **Settings** → **Dashboards** → **Energy**
2. Click **Add Consumption**
3. Select the Energy sensor of each device

On Nexa accounts Rointe reports the month's energy for the whole installation, with a breakdown by room and by device type (radiators, towel rails, thermostats), but not by device. The integration works each device's share out from both breakdowns. For example, a towel rail and an underfloor thermostat in the same bathroom are told apart by the thermostats' total once the other rooms' thermostats are known. Only devices that still cannot be told apart, such as two radiators in one room, share their room's energy evenly. The sensor starts again from zero each month; the Energy Dashboard treats that as a meter reset.

## Troubleshooting

### Devices not appearing

- Verify your Rointe account credentials are correct
- Try switching between Nexa and Legacy API types
- Check the Home Assistant logs for error messages

### Connection issues

- The integration uses cloud polling; ensure your Home Assistant instance has internet access
- Check if the Rointe servers are accessible (try logging into the Rointe app)

### Entity states show "unavailable"

- This usually indicates a temporary connection issue
- The integration will automatically reconnect when the connection is restored

### Download Diagnostics

In Home Assistant, open **Settings → Devices & services**, select your Rointe device, and choose **Download diagnostics** from its three-dot menu. The snapshot shows which device fields Rointe supplied alongside the profile the device uses and the level, target and room temperature the integration derived from them. For an intermittent issue, capture one snapshot during the issue and another when the device is behaving as expected.

### Debug Logging

To enable debug logging, add this to your `configuration.yaml`:

```yaml
logger:
  default: info
  logs:
    custom_components.rointe: debug
```

## Migration from Previous Versions

If you previously used an older version of this integration:

1. Remove the old integration from **Settings** → **Devices & Services**
2. Delete the `custom_components/rointe` folder
3. Delete any `custom_components/rointesdk` folder if present
4. Install the new version via HACS
5. Restart Home Assistant
6. Add the integration again

**Note:** Entity IDs may change after migration. Update any automations, scripts, or dashboards that reference the old entity IDs.

## Issues

Found a bug or have a feature request? Please open an issue on GitHub:

**[Open an Issue](https://github.com/JYewman/rointe_integration/issues)**

When reporting a bug, please include:

- Home Assistant version
- Integration version
- Debug logs (see [Debug Logging](#debug-logging))
- Steps to reproduce the issue

## Contributing

Contributions are welcome via pull requests.

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/my-feature`)
3. Commit your changes (`git commit -am 'Add new feature'`)
4. Push to the branch (`git push origin feature/my-feature`)
5. Open a Pull Request

**[View Open Pull Requests](https://github.com/JYewman/rointe_integration/pulls)**

### Development Setup

```bash
# Clone your fork
git clone https://github.com/JYewman/rointe_integration.git

# Copy to HA custom_components for testing
cp -r custom_components/rointe /path/to/ha/config/custom_components/

# Restart Home Assistant to test changes
```

## License

This project is licensed under the MIT License.

## Acknowledgements

- Thanks to all contributors who have helped improve this integration
- Rointe for manufacturing quality electric radiators
- tggm for the original HCAS integration
