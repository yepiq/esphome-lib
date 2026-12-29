# Device Reference

Include one device package in your ESPHome dashboard configuration and select the hardware profile
that matches the installed module. A profile selects real wiring and MCU capabilities, not just a
display name. Unsupported profiles fail configuration.

Set `name` and `friendly_name` in your dashboard. When migrating an installed device, keep its
existing values to preserve its network identity and Home Assistant presentation.

## ESP32-CAM

Use [esp32-cam.yaml](esp32-cam.yaml) for an ESP32-CAM with Ai-Thinker wiring, PSRAM and a
GC2145 sensor. The [appliance](../packages/appliances/esp32-cam.yaml) supplies the fixed wiring
and [camera component](../components/gc2145_camera/). Use ESPHome 2026.11.0 or later.
The native API and HTTP endpoints have no login. Use a trusted LAN. The camera works without
Home Assistant and accepts OTA updates.

| Browser URL | Result |
| --- | --- |
| `http://esp32-cam.local:8081/` | One JPEG still. Reload for another picture. |
| `http://esp32-cam.local:8080/` | Live MJPEG. Close the tab before switching viewers. |

Both URLs and the native camera default to full-view 800×600 colour JPEGs. Use your configured
hostname or IP address. The stream supports one HTTP viewer at a time. Close it before
opening another viewer. **Reset Reason** reports the last restart cause.

### Calibrating and locking the camera

Use the Home Assistant switches and numbers or the native API. With an auto switch
on, the corresponding numbers track the hardware. Turn it off to hold the current values
and allow writes. Switch choices and manual settings persist across restarts. Allow the
sensor to settle before locking and wait for readback before requesting the next picture.

| Switch | Manual numbers | Raw units on [GC2145 register page 0](https://aithinker-static.oss-cn-shenzhen.aliyuncs.com/docs/Public%20Document%20Center/OpenHardware/cam-d/cam-d200/ChipManual/GalaxyCore-GC2145.pdf) |
| --- | --- | --- |
| Auto Exposure | Exposure | 0–8191 lines (0x03–04) |
| Auto Gain | Gain | 0–255 digital pre-gain (0xB1) |
| Auto White Balance | Red Gain, Blue Gain | 0–255 per channel (0xB3, 0xB5) |

The GC2145 couples exposure and gain in one automatic loop. With both enabled the sensor
controls both. With only one enabled the firmware adjusts that channel from mean brightness.
Locking gain also holds post-gain and the column-gain selector (page 0, bit 0 of 0x25).
Locking white balance holds green along with red and blue. Older builds saved only the
digital gain stages. Upgrading keeps those settings and uses the driver's reset value
for the missing selector. To recalibrate a previously locked unit, enable both Auto
Exposure and Auto Gain, let them stabilize on the reference scene and lock again.

For scripted monitor tests, use the [bench camera](../bench/README.md#esp32-cam).

## Tuya CT Clamp 2EM 80A

One firmware definition supports CB2S and T1-M versions of this two-channel Tuya MCU meter.
Both use the same telemetry datapoints and scaling; only the T1-M profile exposes its additional
alarm settings, buzzer and diagnostic alarm entities. Each variant's cloud model remains a
separate JSON file under `data-models/tuya/things-data-model/`.

```yaml
substitutions:
  name: grid-monitor
  friendly_name: Grid Monitor

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - path: devices/tuya-ct-clamp-2em-80a.yaml
        vars:
          ct_clamp:
            profile: t1m
            channels:
              a_name: Grid
              b_name: Solar
```

The `ct_clamp` include object accepts:

| Field | Default | Accepted Values |
| --- | --- | --- |
| `profile` | `cb2s` | `cb2s`, `t1m` |
| `channels.a_name` | `Channel A` | Channel A's label in entity names |
| `channels.b_name` | `Channel B` | Channel B's label in entity names |

These established dashboard substitutions also remain available:

| Substitution | Default | Meaning |
| --- | --- | --- |
| `uart_tx_pin`, `uart_rx_pin` | `GPIO11`, `GPIO10` | Tuya MCU UART pins |
| `uart_baud_rate` | `9600` | Tuya MCU UART baud rate |
| `channel_a_name`, `channel_b_name` | From `ct_clamp.channels` | Direct channel-label override |
| `power_scale` | `0.1` | Raw power to watts |
| `energy_scale` | `0.01` | Raw energy to kWh |
| `frequency_scale` | `0.01` | Raw frequency to Hz |
| `voltage_scale` | `0.1` | Raw voltage to volts |
| `current_scale` | `0.001` | Raw current to amperes |

The device uses the shared Home Assistant clock, `ha_time`, for Tuya MCU time. Disabling that clock
requires you to provide another time component with that ID; the device cannot simply drop its
time dependency. Its telemetry IDs and T1-M alarm IDs are unchanged across hardware profiles.

## Tuya Socket 1PM

All five packages select BL0937 calibration automatically. To use the package defaults,
keep the usual dashboard include and remove temporary `energy_monitor` and
`bl0937_beken` overrides from the dashboard.

Arrows show the change from ESPHome 2026.10 to 2026.11 and later. A single value applies
to both versions.

| Profile | Voltage divider | Current resistor setting | Current multiplier | Hardware check |
| --- | ---: | ---: | ---: | --- |
| [CBU](tuya-socket-1pm-cbu.yaml) | 785 → 1570 | 0.00102 Ω | 0.45 → 0.90 | Lamp tested |
| [USB CB2S](tuya-socket-1pm-usb-cb2s.yaml) | 860 → 1750 | 0.00148 → 0.00150 Ω | 0.44 → 0.855 | Lamp tested |
| [V1 CB2S](tuya-socket-1pm-v1-cb2s.yaml) | 775 → 1550 | 0.00104 Ω | 0.453 → 0.906 | Lamp tested |
| [V2 CB2S](tuya-socket-1pm-v2-cb2s.yaml) | 750 → 1500 | 0.00101 Ω | 0.442125 → 0.88425 | Lamp tested |
| [T34](tuya-socket-1pm-t34.yaml) | 755 → 1510 | 0.00104 Ω | 0.432 → 0.864 | Lamp tested |

With a 60 W incandescent lamp, all five profiles counted about half as many
power pulses per second on 2026.12.1 as on 2026.10.2. Both USB ports were empty during the
USB socket test. We checked current against measured watts divided by measured volts for
this resistive load. This checks consistency at one load without establishing absolute
accuracy or performance at higher loads.

The V2 CB2S defaults come from one Logen Gold socket. A second unit on the same supply
needed different settings. If you have an individual calibration, recheck all three readings
after updating. An extra current filter multiplies the new default, so divide your target
current multiplier by the package multiplier to get the extra factor.

### V1 CB2S wiring

The [V1 socket template](tuya-socket-1pm-v1-cb2s.yaml) uses the wiring verified on the tested
socket. The [stored `user_param_key`](../data-models/tuya/user-param-key/tuya-socket-1pm-v1-cb2s.json)
is preserved for reference.

| GPIO | Stored assignment | ESPHome configuration | Hardware check |
| --- | --- | --- | --- |
| 7 | Relay (`rl1_pin`) | Active-low button input | Only GPIO7 followed three physical presses with all eight pins configured as inputs. |
| 26 | Network LED (`netled1_pin`) | Active-high relay output | Switching GPIO26 alone turned the 60 W lamp on and off. |
| 23 | Button (`bt1_pin`) | Internal input with pull-up | GPIO23 read low when the relay was on and high when it was off, even during remote switching. |

The earlier template drove GPIO7 and GPIO26 together, so remote switching worked despite the
incorrect assignments. Reading GPIO23 as the button made relay changes look like button presses.
Leaving GPIO23 unconfigured kept the LED lit with the relay off. With the pull-up enabled, the
LED followed the load without a separate LED output. These observations apply to V1 only.

## Tuya Strip Channels

Both Tuya strips accept `enabled_channels` and a [relay-control entity](../packages/modules/README.md#relay-control)
per channel under `vars`. All channels default to local switches.

| Device | Socket channels | USB channel |
| --- | --- | --- |
| [3x2 CB2S](tuya-strip-3x2-cb2s.yaml) | 1 controls sockets 1–2, 2 controls 3–4, 3 controls 5–6 | 4 |
| [4PM](#tuya-strip-4pm) | 1 through 4 individually | 5 |

This 3x2 example uses just the first and third socket pairs.

```yaml
substitutions:
  name: media-power-strip
  friendly_name: Media Power Strip

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - path: devices/tuya-strip-3x2-cb2s.yaml
        vars:
          enabled_channels: [1, 3]
          relay_1_entity:
            name: Media Player
          relay_3_entity:
            name: Serial Bridge
```

Omit `enabled_channels` to select all channels, including USB. Supply unique channel numbers
and leave at least one entity enabled. Unselected channels and those with `enabled: false`
retain only their GPIO outputs. The master button, status LED and reboot buttons skip them.
Use `internal: true` to hide a channel while keeping it on the master button and status LED.

Each `relay_N_entity` accepts `name`, `type` (`switch`, `light` or `valve`), `power_cycle` and the
other relay-control settings. An explicit `name` overrides the legacy `relayN_name` substitution.
The entity's `id` changes the ESPHome entity ID. Keep `relayN_id` for a custom prefix shared
by the output, state and scripts.

The 3x2 defaults for `relay1_id` through `relay4_id` are `socket_1_2`, `socket_3_4`,
`socket_5_6` and `relay_usb`. The corresponding names are `Socket 1&2`, `Socket 3&4`,
`Socket 5&6` and `Relay USB`.

## Tuya Strip 4PM

The `cbu` and `t1u` profiles each provide four switched sockets, a switched USB supply and a BL0942
energy monitor. The physical button turns all [enabled channels](#tuya-strip-channels) off
when any is on, or all on when all are off. The status LED follows their aggregate state.
`Reboot All Relays` cycles only active, participating outputs.

This T1-U example enables all four sockets and leaves USB (channel 5) off.

```yaml
substitutions:
  name: office-power-strip
  friendly_name: Office Power Strip

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - path: devices/tuya-strip-4pm.yaml
        vars:
          power_strip:
            profile: t1u
          enabled_channels: [1, 2, 3, 4]
          relay_1_entity:
            name: Desk Lamp
            type: light
          relay_2_entity:
            name: Router
            power_cycle:
              delay: 10s
```

The `power_strip` include object accepts `profile`, either `cbu` (default) or `t1u`.
Established dashboard substitutions remain available:

| Substitution | Default | Meaning |
| --- | --- | --- |
| `relay1_id` through `relay4_id` | `socket_1` through `socket_4` | Relay-control ID prefixes |
| `relay5_id` | `relay_usb` | USB relay-control ID prefix |
| `relay1_name` through `relay4_name` | `Socket 1` through `Socket 4` | Entity names |
| `relay5_name` | `Relay USB` | USB entity name |
| `relay1_pin` through `relay5_pin` | Profile wiring | Physical relay GPIOs |
| `relay1_inverted` through `relay5_inverted` | `false` | Relay polarity |
| `led_pin` | Profile wiring | Status LED GPIO |
| `led_inverted` | `false` | Status LED polarity |
| `button_pin` | `GPIO22` | Physical master button GPIO |
| `button_pullup`, `button_inverted` | `true`, `true` | Button electrical configuration |

The BL0942 module's `energy` include object is forwarded unchanged; its serial defaults are TX
GPIO11, RX GPIO10, 4800 baud and a 30-second update interval. It accepts `tx_pin`, `rx_pin`,
`baud_rate` and `update_interval`. Changing pin overrides requires matching physical wiring.

## Tuya Thermostat 716

This profile targets the discrete BK7231N on the main PCB and a separate Tuya MCU.
The firmware dump confirms BK7231N and contains the same datapoint schema as the archived
[Things Data Model](../data-models/tuya/things-data-model/tuya-thermostat-716.json).
The R9Lite MCU running 1.1.9 uses UART2 (TX GPIO0, RX GPIO1) at 38400 baud, 8N1.
Leave serial logging disabled on that port. ESPHome API logs remain available.

The MCU ignores the standard Tuya heartbeat and GPIO configuration queries. The
[716 UART adapter](../components/tuya_716_uart/tuya_716_uart.h) answers those two
queries locally. The product response, Wi-Fi acknowledgement and datapoints come
from the MCU. Initial temperature reports require a connected ESPHome API client
such as Home Assistant. Before that connection the MCU acknowledges queries but
withholds the readings. Check for a product ID and fresh temperatures to confirm
communication.

```yaml
substitutions:
  name: room-thermostat
  friendly_name: Room Thermostat

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - devices/tuya-thermostat-716.yaml
```

`uart_tx_pin`, `uart_rx_pin`, and `uart_baud_rate` are dashboard substitutions. The primary
climate exposes Off/Heat and Schedule/Manual presets. It waits for MCU feedback and sends no
restored climate settings at boot. Valve activity comes from read-only DP36, including heating
reported while power is off. A template climate avoids ESPHome 2026.10's native Tuya climate
writing to its `active_state` datapoint when Heat is selected.

Temperature values use the cloud model's factor of 0.1. The advertised setpoint range is
5–300 °C in 0.5 °C steps; upper/lower limit controls also retain the 300 °C cloud ceiling.
These are provisional cloud ranges, not hardware-verified limits. Temperature Unit is treated
as a display setting. Verify whether changing it affects MCU wire values. Supported Features
lists the capabilities reported by DP101, including the bit numbers of undocumented flags.
The R9Lite reports no towel rail or external sensor type code.

Protection switches, sensor mode, calibration, switching differential, temperatures, battery
and fault diagnostics are included. Battery values outside 0–100 report unavailable. External
Temperature and Window Open are observations even though the model marks them writable.
The device uses `ha_time`
for the MCU clock, so disabling the shared HA clock requires another clock with that ID.

### Schedule and night mode

Enable the desired **Workday 1–6** and **Weekend 1–2** time and temperature entities
in Home Assistant. These 16 configuration entities are disabled by default. Schedule Days
shows how Workday Configuration assigns the two groups. In 7 Days mode all days follow
the workday group. The R9Lite still reports both stored weekend events. The Schedule
preset uses the program, and editing it leaves the current preset unchanged.

Keep times in ascending order within each group. Times have minute precision.
Schedule temperatures use 0.5 °C steps within the 716 manual's 5–95 °C range and
must also fall within the lower and upper limits confirmed by the MCU.

**Night Mode** controls the backlight. Set Night Mode Start and End to local times,
including overnight ranges. Night Mode Delay is in seconds. Backlight Brightness
sets the dim level during the delay (1–100%).

The [716 settings component](../components/tuya_716_settings/) reads DP30 as six or
eight four-byte events and DP106 as eight bytes. Each edit preserves the other fields
in the block. Wait for the thermostat to confirm one edit before making another in
that block. If confirmation takes longer than five seconds, the device requests
fresh readings before allowing further edits. No settings are restored at boot.

## Shared Settings

Both families inherit logger defaults. Set `substitutions.log_level` or your dashboard's `logger`
configuration to change verbosity. Neither device adds a release-version bump for a hardware
profile selection.

Pass the [networking object](../packages/modules/networking/README.md) under the device include's
`vars` for network/service settings. Additional minimum ESPHome requirements use the
[additive requirements list](../packages/README.md), not a direct `esphome.min_version` override.

The same identity/logging convention applies to all devices. On ESP32 targets,
`vars.esp32_advanced.flash_chip` selects the flash vendor driver using the value recommended by
that device's boot log. It has no library default; do not assume every board uses the same vendor.
For example, a device reporting `Set flash_chip: winbond` can use:

```yaml
vars:
  esp32_advanced:
    flash_chip: winbond
```

For original ESP32 targets only, the same object also accepts `minimum_chip_revision` and
`sram1_as_iram`; neither has a library default. Do not use those two options on ESP32-C3/S3, or any
of these ESP32 options on ESP8266 or LibreTiny targets. Keep hardware-specific serial logging
disabled where the package requires it.

## Relay Devices

Sonoff BASIC R4/MINIR4, Tuya Mini Switch 1DC/1PM, Relay 1PM 30A and the single-socket profiles
accept `vars.entity`. This is the [relay-control entity object](../packages/modules/README.md#relay-control),
not a native ESPHome entity block. It accepts `type`, `enabled`, `id`, `name`, `icon`, `internal`,
`disabled_by_default`, `restore_mode`, `device_class` (valves), `power`, `control` and `power_cycle`.
The default role is a switch named after the device.

```yaml
substitutions:
  name: dining-switch
  friendly_name: Dining Switch

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - path: devices/tuya-mini-switch-1dc-5a.yaml
        vars:
          entity:
            power:
              restore_mode: RESTORE_DEFAULT_ON
            control:
              mode: detached
              entity_id: light.dining
```

Detached control requires permission for the ESPHome device to perform Home Assistant actions.
The physical integrated button still operates local POWER; the external wall-switch input operates
the selected control target. `entity.enabled: false` removes the entity and its control features,
but leaves the physical output available for your own application.

The 2DC dry relay accepts `relay_1_entity` and `relay_2_entity`. The 4DC accepts those plus
`relay_3_entity` and `relay_4_entity`. Each uses the same entity schema. Partial settings retain
the numbered channel name unless you supply a name. Use `name: None` to use the device name.
The 4DC also accepts
`enabled_channels` (default `[1, 2, 3, 4]`) to select exposed channels. Both dry-relay devices' optional `rf433`
object accepts `enabled` (false), `buffer_size` (16kb), `filter` (150us) and `idle` (4ms).
ESPHome 2026.10 interprets the buffer as bytes on these LibreTiny devices. The new default preserves
the previous pulse capacity. Multiply an existing custom pre-2026.10 buffer value by four to keep
its former capacity; explicit values are passed through as bytes.

### Reboot Buttons

Visible local switches get a `Reboot <name>` button automatically. Unnamed single relays use
`Reboot Relay` and single sockets use `Reboot Socket`. Pressing it cuts power to an active load
for five seconds. An output that is already OFF stays OFF. A second press during the delay
leaves the first cycle running. The controller stays online unless its own connection depends
on the load.

Set these fields in the device include's `vars` to customize a single relay.

```yaml
entity:
  name: Router
  power_cycle:
    name: Restart Internet
    delay: 10s
```

Set `entity.power_cycle.enabled: false` to opt out. Set it to `true` to explicitly include
another enabled role such as a light. The [power-cycle settings](../packages/modules/README.md#relay-power-cycling)
apply to the local output even when control is detached.

Use `relay_1_entity.power_cycle`, `relay_2_entity.power_cycle` and so on for dry relays and
both [Tuya strips](#tuya-strip-channels). Their last channel is USB.
KinCony and Waveshare use `relays.relay1.entity.power_cycle` inside the appliance object.
When at least two channels participate, `Reboot All Relays` starts their cycles together.
Opting out also removes the channel from this button. Physical master buttons keep their
existing channel selection.

Existing strip installations keep their button names and IDs. The default off-time has changed
from three seconds to five, and rebooting now leaves inactive sockets off.

### BASIC R4 Magic Switch

`entity.magic_switch` accepts the following timing options. These are sensor-detection settings,
not a request to change mains wiring. See the [component reference](../components/magic_switch/README.md).

| Field | Default |
| --- | --- |
| `min_pulse`, `max_pulse` | `1ms`, `120ms` |
| `detect_missing_pulses` | `false` |
| `adaptive_min_pulse`, `adaptive_margin` | `750us`, `200us` |
| `phase_tolerance` | `1ms` |
| `recovery_pulses`, `recovery_timeout` | `2`, `150ms` |
| `startup_mask`, `debounce`, `relay_mask` | `2s`, `250ms`, `500ms` |
| `dnd.enabled`, `dnd.name` | `false`, `Do Not Disturb` |

## Garage Opener

The opener has one closed-position contact. CLOSED is contact-confirmed; OPEN means not closed,
not a measured fully open endpoint. Commands use this contact even after a reboot or an external
remote operation. Travel time bounds the movement guard; a closing timeout leaves the door reported
as not closed and allows another explicit CLOSE command. Set travel time for the actual installation
and retain the opener's physical safety systems. From a partial stop, relay-toggle direction depends
on the opener.

| Substitution | Default |
| --- | --- |
| `pulse_duration` | `0.2s` |
| `magnetic_contact_delay` | `0.5s` |
| `door_travel_time` | `30` seconds, initial value of the restored setting |
| `led_pin`, `button_pin`, `relay_pin`, `magnetic_pin` | `GPIO6`, `GPIO7`, `GPIO8`, `GPIO26` |

Optional BLE uses `vars.ble`: `enabled` (false), `name` (derived from friendly name and truncated
to fit advertising), `name_add_mac_suffix` (false), `connection_timeout` (5s). The established
`ble_enabled`, `ble_name`, `ble_name_add_mac_suffix` and `ble_connection_timeout` substitutions
also work. Enabling BLE requires `tuya_garage_opener_ble_command` in `secrets.yaml`.
The [BLE component](../components/bk72xx_ble_server/README.md) describes the protocol and limitations.

## Other Meters

These settings are substitutions unless explicitly called include vars. Calibration values are
product-specific: change them only from measurements or verified protocol information.
Fixed wiring and further electrical overrides are listed in each device's opening substitutions.

| Device | Parameters and defaults |
| --- | --- |
| EARU | `internal_update_interval: 1s` for BL0942 acquisition, `temperature_update_interval: 1s` for protection samples, `external_update_interval: 10s` for reporting and `relay_pulse_duration: 60ms`. See YAML for pin names. |
| CT3 | Include var `tuya_uart_baud_rate: 115200`; some hardware needs 9600. Scales: `voltage_scale: 0.1`, `current_scale: 0.001`, `power_scale: 0.001`, `power_factor_scale: 0.01`, `energy_scale: 0.01`, `frequency_scale: 0.01`. |
| CT16 | `phA_name`/`phB_name`/`phC_name`: Phase A/B/C; `c01_name` through `c16_name`: C01 through C16. Corresponding `_internal` flags and `sol_internal`: false. `voltage_scale: 0.1`, `current_scale: 0.001`, `power_scale: 1`, `freq_scale: 1`, `energy_scale: 0.01`. |
| Feyree EVSE, both products | `uart_tx_pin`, `uart_rx_pin`, `uart_baud_rate` (9600). Single-phase TX/RX GPIO17/GPIO16; three-phase PA14/PA13. `last_charge_energy_scale: 0.1`, `single_charge_energy_scale: 0.01`, `balance_energy_scale: 0.001`; `voltage_scale`, `current_scale`, `power_scale`, `temperature_scale`: 0.1. The two products are not interchangeable. |
| Water-quality 8-in-1 | `scale_temp: 0.1`, `scale_ph: 0.01`, `scale_pro: 0.001`, `scale_cf: 0.01`. |

EARU reports native kWh. Older firmware labeled the same numbers Wh; review existing HA energy
statistics before migrating an older installation. Faster acquisition does not imply faster HA
reporting.

EARU's **Temperature** estimates °C from the [stock profile's P23 input](../data-models/tuya/user-param-key/earu-breaker.json).
**MCU Temperature** is a separate diagnostic. Lower P23 voltage means a higher estimated
temperature. Each one-second estimate is checked against **Max Temperature** before it enters
the ten-second reporting average. A reading above the limit or an invalid ADC sample switches
the relay off and enables maintenance. **Fault** distinguishes a sensor error from a high
temperature. A valid reading below the limit does not automatically turn the relay back on.

The inverse curve replaces `temp_adc_scale`. Existing limits are retained. The curve assumes
a 3.3 V divider and uses [measurements from a related EARU model](https://www.elektroda.com/rtvforum/topic4000643.html)
and [CBU ADC scaling](https://www.elektroda.com/rtvforum/topic3964392-90.html).
The measurements span 22–64 °C. The default 100 °C limit is outside that range. The trip
temperature has not been verified on this model. Keep independent hardware protection in place.

EARU follows ESPHome's recommended LibreTiny and Beken SDK versions. For BK7231N the firmware
corrects LibreTiny 1.13's count-based reading and uses the
[1.14 voltage conversion](https://github.com/libretiny-eu/libretiny/blob/v1.14.0/cores/beken-72xx/arduino/src/wiring_analog.c)
directly when available.


CT16 inherits the shared Beken UART read guard and has no scheduled reboot. The receive buffer
retains LibreTiny's default capacity of 256 bytes. See the
[UART guard component](../components/bk72xx_uart_guard/README.md) for its scope and upstream
removal condition.

## ESP-07 Serial Bridge

Include `devices/esp07-serial-bridge.yaml` and set `name` and `friendly_name` as usual.
The substitutions `uart_baud_rate` (115200) and `tcp_port` (6638) select the UART speed and
TCP listening port. UART framing is 8N1, with TX on GPIO1 and RX on GPIO3. Set the adapter's
switch to UART and cross TX/RX to the target, with a shared ground.

Wi-Fi uses the usual `wifi_ssid` and `wifi_password` secrets. Home Assistant API, OTA and HA time
use the shared networking defaults. TCP/UART forwarding works without an HA connection or clock
sync, and connection-loss reboots remain disabled. Uptime publishes the boot timestamp after the
first HA time sync, giving Home Assistant its usual relative-time display. Until that sync, uptime
remains unknown; forwarding is already available. A later HA disconnect does not clear the timestamp.

Connect with `nc esp07-serial-bridge.local 6638` (substitute your chosen name or IP).
Native [UART TCP](https://esphome.io/components/uart_tcp/) carries raw TCP bytes with one client
connected at a time. UART data received while disconnected is discarded. The bridge does not use
Telnet or RFC2217; clients cannot change baud rate remotely. ESPHome serial logging is disabled,
but the ESP8266 ROM still transmits startup bytes on TX during reset.

Set `tcp_idle_timeout: 5min` in your dashboard substitutions to release the single client slot
after five minutes without a byte in either direction. The timer starts when the client connects
and restarts with each transfer. Continuous serial traffic can keep the connection open.

Omit `tcp_idle_timeout` or set it to `0s` (the default) to leave idle sessions open and keep
the ESPHome 2026.10.0 minimum. Enabling the timeout requires ESPHome 2026.12.0 or later.

## Climate And Air Quality

Pro Breeze, JUMMICO, SCHEEAIR Nova 100 and MT-29 need no product-specific include object for normal
use. Include the exact device and set its identity. Pro Breeze and JUMMICO expose the dehumidifier
as a fan, with product-specific modes, humidity targets and grouped fault diagnostics. JUMMICO's
physical swing button has no verified remote datapoint and is not advertised as remotely controllable.
The ESP-07 serial replacement targets are not firmware for the original Tuya wireless modules.

### MELcutter

Keep MELcutter and MELcutter V2 separate: they use different CN105 drivers and expose different
capabilities. Both accept `default_remote_temperature_entity` (default empty string), the initial
HA sensor entity ID used for external temperature. A restored text setting takes precedence after
first boot. The sensor must report Celsius.

MELcutter V2 exposes a native `Vertical Vane` selector (`Auto`, positions `1`–`5`, `Swing`) and
climate swing modes for off, vertical, horizontal, and both axes. Fixed horizontal vane positions
remain deferred until ESPHome provides a built-in horizontal selector.

For external temperature, allow the ESPHome integration to perform HA actions and provide
`script.get_sensor_value`. The firmware calls it with `entity_id` and expects response data
`{"value": <number>}`. This example belongs in Home Assistant's `scripts.yaml`, **not** ESPHome:

```yaml
get_sensor_value:
  alias: Get Sensor Value
  mode: parallel
  fields:
    entity_id:
      required: true
      selector:
        entity:
          domain: sensor
  sequence:
    - variables:
        raw: "{{ states(entity_id) }}"
    - if:
        - condition: template
          value_template: "{{ not is_number(raw) }}"
      then:
        - stop: Sensor unavailable or non-numeric
          error: true
    - variables:
        result:
          value: "{{ raw | float }}"
    - stop: Return sensor value
      response_variable: result
```

This uses HA's [script response mechanism](https://www.home-assistant.io/docs/scripts/#stopping-a-script-sequence).
Unavailable values cause an error instead of becoming a false zero-degree measurement. The firmware
polls every 30 seconds, validates the returned range, and eventually falls back to the unit's own
sensor when remote readings stop. Test the script response in HA as well as validating the firmware.

## Android TV Remote

[Android TV Remote](android-tv-remote.yaml) uses an ESP32 Dev Module with 4 MB flash.
Home Assistant sends commands over Wi-Fi. The ESP32 sends Bluetooth LE keyboard and
media keys to one TV using [HomeOps BLE Keyboard v0.8.0](https://github.com/HomeOps/esphome-blekeyboard/tree/v0.8.0).
Use ESPHome 2026.11.0 or later for action parameter defaults. No keypad wiring is needed.

Use this in ESPHome Device Builder with `wifi_ssid` and `wifi_password` in `secrets.yaml`.

```yaml
substitutions:
  name: android-tv-remote
  friendly_name: Android TV Remote

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - devices/android-tv-remote.yaml
```

1. Flash the device with your Wi-Fi credentials and add it to Home Assistant through ESPHome.
2. Press **Pair TV** under **Configuration** on the Home Assistant device page or on the
   numpad card. On the TV, open **Settings → Remotes & Accessories → Pair accessory**,
   select **Android TV Remote** and confirm. Wait for **TV Connected** in Home Assistant.
3. Open a search field on the TV and try **Digit 0**, **Digit 1**, **Digit 1**. The buttons use
   the keyboard number row, so Num Lock does not affect them. **OK** sends the remote's
   D-pad center command (HID Menu Pick). Use **Enter** for keyboard text fields.

**TV Paired** means a bond is saved. **TV Connected** means the authenticated link is
active. The ESP32 stays silent on boot, after disconnection and after **Unpair TV**.
It only advertises during the following windows.

| Button | When disconnected | When connected |
|---|---|---|
| Pair TV | Opens discovery until a connection or two minutes | Leaves the link alone |
| Connect | Advertises to the saved TV for the Wake Window | Leaves the link alone |
| Power | Same as Connect | Sends one power key |

**Wake Window** is adjustable from 1 to 120 seconds and defaults to 8. **Connect** and
disconnected **Power** require a saved TV. Neither sends a key on reconnection. Use
**Connect** after restarting the ESP32 and wait for **TV Connected** before sending keys.
Waking a sleeping box requires Bluetooth wake support on the box.

To switch TVs, press **Unpair TV** and forget **Android TV Remote** in the old TV's
accessory settings. Then follow step 2 on the new TV.

For a three-column numpad, add a **Manual** card to your Home Assistant dashboard and paste
the [numpad card YAML](../docs/android-tv-remote-card.yaml). Check entity IDs and action
prefixes if you changed the node name. Tap **Wake Window** to adjust the duration.

### Sending a channel

Call `send_channel` with one to six digits. Quote the channel to preserve leading zeros.
The optional `gap_ms` is the pause after each release before the next key (0–60000 ms,
default 150). The optional `ok` defaults to true. Set it to false to omit the final D-pad
center press. Clients that require all API arguments, including direct calls through
`aioesphomeapi.execute_service`, should pass both values explicitly.

```yaml
action: esphome.android_tv_remote_send_channel
data:
  channel: "007"
  gap_ms: 150
  ok: true
```

A busy or disconnected remote rejects a channel request. A disconnect cancels outstanding
presses. For scripted testing, use the [bench remote](../bench/README.md#android-tv-remote).

## RF Fan Control

`fan433.radio.profile` selects `lilygo` (default) or `esp32dev_cc1101`. Each `fan433.fans` item is
either a numeric address or an object with `address`, optional `id` and optional `name`. Defaults
are `fan_<four-digit-lowercase-hex>` and `Fan <four-digit-uppercase-hex>`.

```yaml
substitutions:
  name: ventilation
  friendly_name: Ventilation

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - path: devices/fan-control-433.yaml
        vars:
          fan433:
            radio:
              profile: lilygo
            fans:
              - address: 0x36F2
                name: Outlet
              - address: 0x7D5B
                name: Inlet
            combined:
              name: None
              members:
                - address: 0x36F2
                  direction: out
                - address: 0x7D5B
                  direction: in
```

The optional `combined` object accepts `id` (default `combined_fan`), `name` (default `None`),
and `members`. Members refer to declared addresses and set `direction: out` (default) or `in`.
Individual fans remain exposed; hide them with native `!extend` plus `internal: true` if desired.
Each individual fan has a `<fan_id>_synchronize` button. State is assumed, not confirmed by RF
feedback. Synchronization deliberately runs the fan to a known speed endpoint before restoring
the requested state.

Protocol substitutions:

| Fields | Defaults |
| --- | --- |
| `rf_frequency` | `433.92MHz` |
| `fan_short_us`, `fan_long_us`, `fan_gap_us`, `fan_repeat_count` | `400`, `1200`, `11900`, `4` |
| `fan_cmd_on`, `fan_cmd_off` | `0x0A`, `0x0D` |
| `fan_cmd_out_plus`, `fan_cmd_out_minus`, `fan_cmd_in_plus`, `fan_cmd_in_minus` | `0x0B`, `0x0C`, `0x0E`, `0x0F` |
| `fan_speed_count`, `fan_restore_mode`, `fan_command_pause` | `6`, `RESTORE_DEFAULT_OFF`, `100ms` |
| `fan_direction_out`, `fan_direction_in` | `FORWARD`, `REVERSE` |
| `fan_sync_direction`, `fan_sync_endpoint`, `fan_sync_saturation_count` | `out`, `min`, `6` |
| `rf_learn_window_ms`, `rf_learn_window_s` | `30000`, `30`; keep these equivalent |

## wMBus

Set `board_profile` to match the [radio wiring](../packages/appliances/radio-transceiver/README.md#wiring-and-ownership).

| `board_profile` | Receiver | Display |
| --- | --- | --- |
| `heltec` (default) | Heltec WiFi LoRa 32 V2 | OLED |
| `lilygo` | LilyGO TTGO LoRa32 V2.1 | OLED |
| `cc1101` | Configurable ESP32 and CC1101, defaults to ESP32-C3 with GDO0 on GPIO0 | None |
| `esp32dev_cc1101` | Classic ESP32 DevKit with the RF fan wiring, GDO0 on GPIO26 | None |

**For 868.95 MHz meters, use an 868 MHz CC1101 module and antenna.** Changing the frequency
in firmware leaves a 433 MHz module's RF matching network unchanged. Both CC1101 profiles
use GDO0 as the receive interrupt and leave GDO2 unused. The receiver firmware replaces fan control.

For a receive-only test, use this dashboard configuration. The optional `cc1101` block shows
the default wiring. Omit it for this exact board, or override individual fields. Use an ESP32
[board package](../packages/boards/espressif) basename without `.yaml`. Changing the board
alone keeps the same pins. Each pin accepts a GPIO name or a pin mapping.

```yaml
substitutions:
  name: wmbus-cc1101
  friendly_name: wMBus CC1101
  board_profile: cc1101
  log_level: DEBUG
  cc1101:
    board: esp32-c3-devkitm-1
    pins:
      clk: {number: GPIO2, ignore_strapping_warning: true}
      mosi: GPIO3
      miso: GPIO4
      cs: GPIO1
      gdo0: GPIO0

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - devices/wmbus.yaml
```

DEBUG logs include frame contents and RSSI. Omit `log_level` to inherit the library default.

For decoded readings, include one meter profile per physical meter. Each `meter.id` must be
unique. The eight-digit radio meter ID is separate from the HA entity ID.

```yaml
substitutions:
  name: water-radio
  friendly_name: Water Radio
  board_profile: cc1101

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - devices/wmbus.yaml
      - path: packages/modules/wmbus/qwater-meter.yaml
        vars:
          meter:
            id: main_water
            name: Water Main
            meter_id: 0x12345678
```

The [QWater profile](../packages/modules/README.md#qwater-meters) documents units and prerequisites.
Other meter types need their own driver and entities; adding QWater does not decode arbitrary meters.

## Other Hardware Profiles

| Device | Configuration |
| --- | --- |
| Vevor 7-in-1 | Substitutions `board_profile: lilygo` (`heltec` also supported) and `weather_station_frequency: 868.350Mhz`. Match the transmitter band. `receiver_version` is project metadata, not a calibration setting. |
| BLE advertising proxy | Include var `ble_proxy.board: esp32dev`; select a matching BLE-capable board package basename. `esp32_advanced` stays a sibling var, not a field inside `ble_proxy`. |
| Ceiling lights | V1 CBU and V2 CBU/WL2H are distinct pin profiles. V2's `chip` substitution can select `cbu` or `wl2h`; prefer the matching device filename. |
| Weather ePaper panel | `weather_entity: weather.openweathermap`, `forecast_update_min: 30`, `view_swap_s: 30`, `full_update_every: 30`. Needs HA weather state/forecast actions, action permission and matching display wiring. |
| Irrigation controller | Bench draft only. Loaded-output measurements and final button behavior are pending in the YAML; do not deploy it to unattended irrigation. |

Integrated board examples use their corresponding [appliance APIs](../README.md#hardware-appliances).
Appliances own physical wiring; applications supply LVGL pages, Modbus controllers/registers or
radio protocol logic as appropriate. Do not add another board package to an appliance-based device.

### Vevor receiver tuning

Both Vevor profiles use a 1 MHz SPI clock between the ESP32 and the SX127x. This restored
reception on a LilyGO running ESPHome 2026.12.1 after repeated checksum failures at 8 MHz.
The SPI clock is independent of the station frequency and over-the-air bitrate.

ESPHome 2026.12 and later provide two additional controls for the LilyGO and Heltec receivers.
Older builders keep the fixed frequency. Both profiles use the existing `weather_station_frequency`
as the centre frequency.

- **Noise Floor** shows the background power in dBm while the radio listens between packets.
- **Frequency Offset** shifts reception by up to 50 kHz either way in 1 kHz steps. For example,
  +5 kHz moves the default 868.350 MHz centre to 868.355 MHz. Enter zero to return to the centre.

Compare changes in the valid, missed and invalid packet counts over equal time intervals.
The offset resets to zero on reboot. To keep a successful setting, put the resulting absolute
frequency in `weather_station_frequency` for the next build.

## Entity Roles

- Primary entity: the device's main switch, light, fan, cover or climate entity. A name of `None`
  uses the device name; it is intentional, not a placeholder.
- Everyday controls: modes, targets and actions used during normal operation, without a config
  or diagnostic category.
- Configuration: tuning and persistent preferences, using `entity_category: config`.
- Diagnostics: faults, identification and service measurements, using `entity_category: diagnostic`.

`internal: true` removes an entity from HA; `disabled_by_default: true` lets HA offer it disabled
until you enable it. These are different from the entity category. Device-specific exceptions are
visible in the YAML. Native ESPHome `!extend` overrides can customize entities without changing the
package; preserve their IDs when doing so.
