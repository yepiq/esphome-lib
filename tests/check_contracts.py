"""Assertions about resolved configuration, beyond schema validity."""

import json
from pathlib import Path
import sys

from esphome import config_validation as cv, pins
from esphome.config import iter_components, path_context, read_config
from esphome.const import __version__
from esphome.core import CORE


def entity(config, domain, name):
    return next(item for item in config.get(domain, []) if str(item.get("id")) == name)


def ids(config, domain):
    return {str(item["id"]) for item in config.get(domain, []) if "id" in item}


def enabled(value):
    return str(value).lower() == "true"


def check_socket(config):
    profile = config["esphome"]["name"].removeprefix("tuya-socket-1pm-")
    if profile == "v1-cb2s":
        assert ids(config, "output") == {"relay_power_output"}
        relay = entity(config, "output", "relay_power_output")["pin"]
        button = entity(config, "binary_sensor", "relay_integrated_button")["pin"]
        indicator = entity(config, "binary_sensor", "relay_indicator_sense")
        assert relay["number"] == 26 and not relay["inverted"]
        assert button["number"] == 7 and button["inverted"] and button["mode"]["pullup"]
        assert indicator["internal"] and indicator["pin"]["number"] == 23
        mode = indicator["pin"]["mode"]
        assert mode["input"] and mode["pullup"] and not mode["output"]
        assert not any(key.startswith("on_") for key in indicator)

    legacy = cv.Version.parse(__version__) < cv.Version(2026, 11, 0)
    # Each pair is (divider, resistor, current multiplier) before and after 2026.11.
    october, current = {
        "cbu": ((785, 0.00102, 0.45), (1570, 0.00102, 0.90)),
        "usb-cb2s": ((860, 0.00148, 0.44), (1750, 0.00150, 0.855)),
        "v1-cb2s": ((775, 0.00104, 0.453), (1550, 0.00104, 0.906)),
        "v2-cb2s": ((750, 0.00101, 0.442125), (1500, 0.00101, 0.88425)),
        "t34": ((755, 0.00104, 0.432), (1510, 0.00104, 0.864)),
    }[profile]
    assert str(config["bl0937_beken"]["sensor_id"]) == "energy_monitor"
    check_bl0937(config, october if legacy else current, 10 if profile == "usb-cb2s" else 30)


def check_bl0937(config, calibration, interval):
    divider, resistor, multiplier = calibration
    assert config["esphome"]["min_version"] == "2026.10.0"
    meter = entity(config, "sensor", "energy_monitor")
    assert meter["model"] == "BL0937" and meter["platform"] == "hlw8012"
    assert meter["cf_pin"]["inverted"] and meter["cf1_pin"]["inverted"]
    assert meter["voltage_divider"] == divider and meter["current_resistor"] == resistor
    current_filter, = meter["current"]["filters"]
    assert current_filter["multiply"] == multiplier
    assert meter["update_interval"].total_milliseconds == interval * 1000


def check_wmbus(config, substitutions):
    profile = substitutions.get("test_wiring", substitutions.get("board_profile", "heltec"))
    board, clk, mosi, miso, cs, irq, reset = {
        "cc1101": ("esp32-c3-devkitm-1", 2, 3, 4, 1, 0, None),
        "custom": ("esp32-s3-devkitc-1", 12, 11, 13, 10, 9, None),
        "partial": ("esp32-c3-devkitm-1", 2, 3, 4, 1, 6, None),
        "esp32dev_cc1101": ("esp32dev", 18, 23, 19, 5, 26, None),
        "heltec": ("heltec_wifi_lora_32_V2", 5, 27, 19, 18, 35, 14),
        "lilygo": ("ttgo-lora32-v21", 5, 27, 19, 18, 33, 23),
    }[profile]
    assert config["esp32"]["board"] == board
    spi = entity(config, "spi", "radio_spi")
    assert (spi["clk_pin"]["number"], spi["mosi_pin"]["number"], spi["miso_pin"]["number"]) == (clk, mosi, miso)
    radio = entity(config, "wmbus_radio", "radio_transceiver")
    assert str(radio["spi_id"]) == "radio_spi"
    assert radio["frequency"] == 868950000
    assert radio["cs_pin"]["number"] == cs and radio["irq_pin"]["number"] == irq
    actions = [action for trigger in radio["on_frame"] for action in trigger["then"]]
    assert any("logger.log" in action for action in actions)
    if reset is None:
        assert radio["radio_type"] == "CC1101" and "reset_pin" not in radio
        assert not {"display", "font", "i2c", "cc1101", "remote_transmitter", "remote_receiver"} & config.keys()
        assert "radio_status_led" not in ids(config, "output")
        assert "wmbus_frame_count" not in ids(config, "globals")
        assert len(actions) == 1
    else:
        assert radio["radio_type"] == "SX1276" and radio["reset_pin"]["number"] == reset
        assert "lambda" in entity(config, "display", "radio_display")
        assert "radio_status_led" in ids(config, "output")
        assert "wmbus_frame_count" in ids(config, "globals")
        assert any("repeat" in action for action in actions)


def check_vevor(config, substitutions):
    centre = int(cv.frequency(substitutions.get("weather_station_frequency", "868.350MHz")))
    radio = entity(config, "sx127x", "radio_transceiver")
    assert radio["data_rate"] == 1_000_000
    assert radio["frequency"] == centre and radio["rx_start"]
    assert config["esphome"]["min_version"] == "2026.10.0"
    floors = [s for s in config["sensor"] if "noise_floor" in s]
    offsets = [n for n in config.get("number", []) if str(n.get("id")) == "vevor_frequency_offset"]
    if cv.Version.parse(__version__) < cv.Version(2026, 12, 0):
        assert not floors and not offsets
        return

    floor, = floors
    assert floor["platform"] == "sx127x" and str(floor["sx127x_id"]) == "radio_transceiver"
    assert str(floor["noise_floor"]["id"]) == "vevor_noise_floor"
    offset, = offsets
    assert offset["platform"] == "template" and offset["unit_of_measurement"] == "kHz"
    assert (offset["min_value"], offset["max_value"], offset["step"]) == (-50, 50, 1)
    assert offset["initial_value"] == 0 and not offset["restore_value"]
    action = offset["set_action"]["then"][0]["sx127x.set_frequency"]
    assert str(action["id"]) == "radio_transceiver"
    assert str(centre) in action["frequency"].value and "x * 1000" in action["frequency"].value
    # Native platform sources live in separate subdirectories of the two components.
    sources = {r.resource for domain, component in iter_components(config)
               if domain in ("sensor.sx127x", "number.template") for r in component.resources}
    assert {"sx127x_sensor.cpp", "template_number.cpp"} <= sources


def check_ct2(config, substitutions):
    profile = substitutions.get("test_profile", "cb2s")
    assert config["bk72xx"]["board"] == ("t1-m" if profile == "t1m" else "cb2s")
    uart = entity(config, "uart", "tuya_uart")
    for key, default in (("tx_pin", "GPIO11"), ("rx_pin", "GPIO10")):
        assert uart[key]["number"] == int(substitutions.get(f"uart_{key}", default).removeprefix("GPIO"))
    assert uart["baud_rate"] == int(substitutions.get("uart_baud_rate", 9600))
    if profile == "cb2s" and uart["tx_pin"]["number"] == 0:
        assert config["logger"]["baud_rate"] == 0, "CB2S UART2 is in use by the meter"
    assert str(config["tuya"]["uart_id"]) == "tuya_uart"
    assert str(config["tuya"]["time_id"]) == "ha_time"
    channels = {c: substitutions.get(f"test_channel_{c}_name", f"Channel {c.upper()}") for c in "ab"}
    for channel, label in channels.items():
        assert entity(config, "text_sensor", f"current_flow_{channel}")["name"] == f"Flow Direction {label}"
        for prefix, name, unit, decimals, device_class, state_class in (
            ("power", "Power", "W", 1, "power", "measurement"),
            ("current", "Current", "A", 3, "current", "measurement"),
            ("power_factor", "Power Factor", "%", 0, "power_factor", "measurement"),
            ("energy_consumed", "Energy Consumed", "kWh", 2, "energy", "total_increasing"),
            ("energy_produced", "Energy Produced", "kWh", 2, "energy", "total_increasing"),
        ):
            sensor = entity(config, "sensor", f"{prefix}_{channel}")
            assert sensor["name"] == f"{name} {label}"
            assert (sensor["unit_of_measurement"], sensor["accuracy_decimals"]) == (unit, decimals)
            assert (sensor["device_class"], sensor["state_class"]) == (device_class, state_class)
    callbacks = {item["sensor_datapoint"]: item for item in config["tuya"]["on_datapoint_update"]}
    scaled = {101: ("power_a", "power_scale"), 105: ("power_b", "power_scale"),
              106: ("energy_consumed_a", "energy_scale"), 107: ("energy_produced_a", "energy_scale"),
              108: ("energy_consumed_b", "energy_scale"), 109: ("energy_produced_b", "energy_scale"),
              111: ("frequency", "frequency_scale"), 112: ("voltage", "voltage_scale"),
              113: ("current_a", "current_scale"), 114: ("current_b", "current_scale"),
              115: ("total_power", "power_scale"), 130: ("energy_consumed", "energy_scale"),
              131: ("energy_produced", "energy_scale")}
    assert callbacks.keys() == scaled.keys() | {102, 104, 110, 121}
    for dp, (name, scale) in scaled.items():
        assert callbacks[dp]["datapoint_type"] == "int"
        body = callbacks[dp]["then"][0]["lambda"].value
        assert body == f"id({name}).publish_state(x * {config['substitutions'][scale]});"
    for dp, channel in ((102, "a"), (104, "b")):
        body = callbacks[dp]["then"][0]["lambda"].value
        assert callbacks[dp]["datapoint_type"] == "enum" and "if (x == 0)" in body
        assert f'id(current_flow_{channel}).publish_state("Forward");' in body
        assert f'id(current_flow_{channel}).publish_state("Reverse");' in body
    for dp, channel in ((110, "a"), (121, "b")):
        assert callbacks[dp]["then"][0]["lambda"].value == f"id(power_factor_{channel}).publish_state(x);"
    numbers = {item["number_datapoint"]: item for item in config["number"]}
    assert (numbers[129]["min_value"], numbers[129]["max_value"], numbers[129]["step"]) == (3, 60, 1)
    alarms = [item for item in config["binary_sensor"] if item["platform"] == "tuya"]
    switches = [item for item in config.get("switch", []) if item["platform"] == "tuya"]
    if profile == "t1m":
        assert numbers.keys() == {129, 137, 138, 139, 140, 145, 146}
        assert {item["sensor_datapoint"] for item in alarms} == {141, 142, 143, 144, 147, 148}
        assert {item["switch_datapoint"] for item in switches} == {132, 133, 134, 135, 136, 149, 150}
        assert all(item["entity_category"] == "config" for dp, item in numbers.items() if dp != 129)
        assert all(item["entity_category"] == "config" for item in switches)
        assert all(item["entity_category"] == "diagnostic" and item["device_class"] == "problem" for item in alarms)
        boot = next(item for item in config["esphome"]["on_boot"] if item["priority"] == 800)
        body = boot["then"][0]["lambda"].value
        assert all(f"id({item['id']}).publish_state(false);" in body for item in alarms)
    else:
        assert numbers.keys() == {129} and not alarms and not switches
        assert not any(item["priority"] == 800 for item in config["esphome"]["on_boot"])


def check_master(action, prefixes):
    assert [str(item["binary_sensor.is_on"]["id"]) for item in action["condition"]["or"]] == [f"{p}_power_state" for p in prefixes]
    for branch, command in (("then", "off"), ("else", "on")):
        assert [str(item["script.execute"]["id"]) for item in action[branch]] == [f"{p}_power_{command}" for p in prefixes]


def check_cycles(config, names, delays=None):
    scripts = {f"{prefix}_power_cycle" for prefix in names}
    assert {i for i in ids(config, "script") if i.endswith("_power_cycle")} == scripts
    assert {i for i in ids(config, "button") if i.endswith("_power_cycle_button")} == {f"{i}_button" for i in scripts}
    for prefix, name in names.items():
        cycle = f"{prefix}_power_cycle"
        button = entity(config, "button", f"{cycle}_button")
        assert button["name"] == name and not button.get("internal") and not button["disabled_by_default"]
        assert str(button["on_press"][0]["then"][0]["script.execute"]["id"]) == cycle
        script = entity(config, "script", cycle)
        assert script["mode"] == "single" and len(script["then"]) == 1
        guard = script["then"][0]["if"]
        assert str(guard["condition"]["binary_sensor.is_on"]["id"]) == f"{prefix}_power_state"
        assert not guard.get("else")
        off, delay, on = guard["then"]
        assert str(off["script.execute"]["id"]) == f"{prefix}_power_off"
        assert delay["delay"].total_milliseconds == (delays or {}).get(prefix, 5000)
        assert str(on["script.execute"]["id"]) == f"{prefix}_power_on"


def check_cycle_group(config, group, members, name="Reboot All Relays"):
    if len(members) < 2:
        assert f"{group}_cycle" not in ids(config, "button")
        return
    reboot = entity(config, "button", f"{group}_cycle")
    assert reboot["name"] == name
    actions = reboot["on_press"][0]["then"]
    assert [str(item["script.execute"]["id"]) for item in actions] == [f"{r}_power_cycle" for r in members]


def check_relay_group(config, group, relays, state_id, indicator_id):
    status = entity(config, "binary_sensor", state_id)
    assert "".join(status["lambda"].value.split()) == "return" + "||".join(f"id({r}_power_state).state" for r in relays) + ";"
    indicator = status["on_state"][0]["then"][0]["if"]
    assert str(indicator["condition"]["binary_sensor.is_on"]["id"]) == state_id
    assert str(indicator["then"][0]["light.turn_on"]["id"]) == indicator_id
    assert str(indicator["else"][0]["light.turn_off"]["id"]) == indicator_id
    boot = next(hook["then"][0]["if"] for hook in config["esphome"]["on_boot"]
                if hook["priority"] == -100 and "if" in hook["then"][0]
                and str(hook["then"][0]["if"].get("condition", {}).get("binary_sensor.is_on", {}).get("id")) == state_id)
    assert str(boot["then"][0]["light.turn_on"]["id"]) == indicator_id
    assert str(boot["else"][0]["light.turn_off"]["id"]) == indicator_id
    action = entity(config, "script", f"{group}_toggle")["then"][0]["if"]
    assert str(action["condition"]["binary_sensor.is_on"]["id"]) == state_id
    for branch, command in (("then", "off"), ("else", "on")):
        assert [str(item["script.execute"]["id"]) for item in action[branch]] == [f"{r}_power_{command}" for r in relays]


def check_strip_cycles(config, members):
    check_cycles(config, {r: "Reboot " + entity(config, "switch", f"{r}_power_relay")["name"] for r in members})
    check_cycle_group(config, "strip_power", members)


def check_strip4(config, substitutions):
    profile = substitutions.get("test_profile", "cbu")
    is_cbu = profile == "cbu"
    assert config["bk72xx"]["board"] == ("cbu" if is_cbu else "t1-u")
    pins = [6, 7, 8, 9, 26] if is_cbu else [26, 9, 24, 21, 6]
    relays = [substitutions.get(f"relay{i}_id", f"socket_{i}" if i < 5 else "relay_usb") for i in range(1, 6)]
    for i, (prefix, pin) in enumerate(zip(relays, pins), 1):
        output = entity(config, "output", f"{prefix}_power_output")
        assert output["pin"]["number"] == pin and not output["pin"]["inverted"]
        relay = entity(config, "switch", f"{prefix}_power_relay")
        assert relay["name"] == substitutions.get(f"relay{i}_name", f"Socket {i}" if i < 5 else "Relay USB")
        assert relay["restore_mode"] == "RESTORE_DEFAULT_OFF"
        assert {f"{prefix}_power_{command}" for command in ("on", "off")} <= ids(config, "script")
    first_cycles = config["substitutions"].get("test_cycle", {}).get("enabled", True)
    check_strip_cycles(config, relays if first_cycles else relays[1:])
    led = entity(config, "output", "led_output")
    assert led["pin"]["number"] == (20 if is_cbu else 23) and not led["inverted"]
    status = entity(config, "binary_sensor", "power_status")
    assert status["name"] == "Power Status"
    check_relay_group(config, "strip_power", relays, "power_status", "status_led")
    button = next(item for item in config["binary_sensor"] if item["platform"] == "gpio")
    assert button["pin"]["number"] == 22 and button["pin"]["inverted"] and button["pin"]["mode"]["pullup"]
    assert str(button["on_press"][0]["then"][0]["script.execute"]["id"]) == "strip_power_toggle"
    energy = config["substitutions"].get("test_energy", {})
    meter = entity(config, "sensor", "energy_monitor")
    assert meter["platform"] == "bl0942"
    assert meter["update_interval"] == cv.positive_time_period_milliseconds(energy.get("update_interval", "30s"))
    assert meter["energy"]["unit_of_measurement"] == "kWh"
    assert config["uart"][0]["baud_rate"] == energy.get("baud_rate", 4800)
    assert (config["uart"][0]["tx_pin"]["number"], config["uart"][0]["rx_pin"]["number"]) == (11, 10)
    if "test_networking" in substitutions:
        assert not {"wifi", "ethernet", "network", "api", "ota", "mdns"} & config.keys()


def check_ct16_frame(config):
    assert not config.get("uart")
    assert str(config["tuya"]["uart_id"]) == "tuya_uart"
    assert str(entity(config, "text_sensor", "tuya_product_info")["uart_id"]) == "tuya_uart"
    assert any(dp["sensor_datapoint"] == 101 and dp["datapoint_type"] == "raw"
               for dp in config["tuya"]["on_datapoint_update"])
    inject, = [step["virtual_uart.inject_rx"] for boot in config["esphome"]["on_boot"]
               for step in boot["then"] if "virtual_uart.inject_rx" in step]
    assert str(inject["id"]) == "tuya_uart"
    frame = bytes(inject["data"])
    assert frame[:4] == b"\x55\xaa\x03\x07"
    assert int.from_bytes(frame[4:6], "big") == len(frame) - 7
    assert sum(frame[:-1]) % 256 == frame[-1]
    assert frame[6:10] == bytes([101, 0, 0, 13])
    assert [int.from_bytes(frame[i:i + 4], "little") for i in (10, 14, 18)] == [2300, 1000, 230]
    assert frame[23:27] == bytes([115, 2, 0, 4])
    assert int.from_bytes(frame[27:-1], "big") == 12345


def check_ct16(config, substitutions, virtual=False):
    for number in range(1, 17):
        name = substitutions.get(f"c{number:02d}_name", f"C{number:02d}")
        internal = enabled(substitutions.get(f"c{number:02d}_internal", False))
        for suffix, label, unit, device_class, decimals in (
            ("current", "Current", "A", "current", 3), ("power", "Power", "W", "power", 0),
        ):
            sensor = entity(config, "sensor", f"circuit_{number}_{suffix}")
            assert sensor["name"] == f"{name} {label}" and sensor["internal"] == internal
            assert (sensor["unit_of_measurement"], sensor["device_class"], sensor["accuracy_decimals"]) == (unit, device_class, decimals)
            assert sensor["state_class"] == "measurement"
        energy = next(item for item in config["sensor"] if item.get("sensor_datapoint") == 114 + number)
        assert energy["name"] == f"{name} Energy" and energy["internal"] == internal
        assert str(energy["tuya_id"]) == "my_meter"
        assert (energy["unit_of_measurement"], energy["state_class"], energy["accuracy_decimals"]) == ("kWh", "total_increasing", 2)
        assert energy["filters"][0]["multiply"] == float(substitutions.get("energy_scale", 0.01))
        assert energy["filters"][1]["clamp"]["min_value"] == 0
        assert energy["filters"][1]["clamp"]["max_value"] == 20000000
        detected = entity(config, "binary_sensor", f"circuit_{number}_ct_detected")
        solar = entity(config, "binary_sensor", f"circuit_{number}_solar_configured")
        assert detected["name"] == f"{name} CT Clamp" and detected["internal"] == internal
        assert solar["name"] == f"{name} Solar Mode"
        assert solar["internal"] == (internal or enabled(substitutions.get("sol_internal", False)))
        assert detected["entity_category"] == solar["entity_category"] == "diagnostic"
        assert detected["device_class"] == "plug" and solar["icon"] == "mdi:solar-power"
    assert len([s for s in config["sensor"] if s.get("sensor_datapoint", 0) in range(115, 131)]) == 16
    if virtual:
        check_ct16_frame(config)
    uart = entity(config, "virtual_uart" if virtual else "uart", "tuya_uart")
    assert uart["baud_rate"] == 115200 and uart["rx_buffer_size"] == 256
    assert "bk72xx_uart_guard" in config
    assert "LT_SERIAL_BUFFER_SIZE" not in config["bk72xx"]["framework"]["options"]
    assert "tuya_uart_rx_overflows" not in ids(config, "sensor")
    assert not any(item["platform"] == "bk72xx_uart_guard" for item in config["sensor"])
    assert not any(item.get("on_time") for item in config.get("time", []))


def check_fan_power(config, fan_id, power_id, condition):
    fan = entity(config, "fan", fan_id)
    action = fan["on_state"][0]["then"][0]["if"]
    assert action["condition"]["lambda"].value == condition
    power = action["then"][0]["if"]
    assert power["condition"]["lambda"].value == "return x->state;"
    for branch, state, command in (("then", "off", "on"), ("else", "on", "off")):
        change = power[branch][0]["if"]
        assert str(change["condition"][f"switch.is_{state}"]["id"]) == power_id
        assert str(change["then"][0][f"switch.turn_{command}"]["id"]) == power_id
    assert len(power["else"]) == 1
    return power["then"][1:]


def check_dehumidifier(config):
    jummico = "jummico_fan" in ids(config, "fan")
    prefix = "jummico" if jummico else "pb"
    fan = entity(config, "fan", f"{prefix}_fan")
    assert fan["name"] == "" and not fan.get("internal", False) and fan["speed_count"] == 2
    assert fan["has_oscillating"] == (not jummico)
    assert fan["restore_mode"] == ("RESTORE_DEFAULT_OFF" if jummico else "NO_RESTORE")
    if not jummico:
        assert fan["platform"] == "command_fan" and fan["on_control"]
    running = check_fan_power(config, f"{prefix}_fan", f"{prefix}_power_dp",
                              "return !id(jummico_syncing_fan);" if jummico else "return !id(pb_syncing_fan);")
    assert len(running) == 1 and "const int want_speed" in running[0]["lambda"].value
    callbacks = {dp["sensor_datapoint"]: dp for dp in config["tuya"]["on_datapoint_update"]}
    assert callbacks.keys() == ({1, 4, 19} if jummico else {1, 4, 6, 8, 11})
    assert callbacks[1]["datapoint_type"] == "bool"
    assert callbacks[4 if jummico else 6]["datapoint_type"] == "enum"
    if not jummico:
        assert callbacks[4]["datapoint_type"] == "any"
        target = entity(config, "number", "pb_target_humidity")
        assert target["platform"] == "template" and target["name"] == "Target Humidity"
        assert not target.get("internal") and target["device_class"] == "humidity"
        assert (target["min_value"], target["max_value"], target["step"]) == (30, 80, 1)
        assert target["unit_of_measurement"] == "%" and target["mode"] == "BOX"
        assert not target["optimistic"] and target["update_interval"].total_milliseconds == 0xFFFFFFFF
        assert entity(config, "interval", "pb_humidity_sync")["interval"].total_milliseconds == 250
    for label in ("Mode", "Countdown"):
        assert next(s for s in config["select"] if s["name"] == label)["entity_category"] == "config"
    assert next(s for s in config["switch"] if s["name"] == "Child Lock")["entity_category"] == "config"
    power = entity(config, "switch", f"{prefix}_power_dp")
    assert power["internal"] and power["switch_datapoint"] == 1
    faults = [s for s in config["binary_sensor"] if s.get("name", "").startswith("Fault:")]
    assert len(faults) == (8 if jummico else 6)
    assert all(s["entity_category"] == "diagnostic" and s["device_class"] == "problem" for s in faults)
    assert config["esphome"]["project"]["version"] == ("0.1.0" if jummico else "0.9.0")
    assert config["logger"]["level"] == "INFO" and config["logger"]["baud_rate"] == 0


def check_fan433(config, substitutions):
    learn_only = config["esphome"]["name"] == "fan-control-433"
    if learn_only:
        fans = []
    elif enabled(substitutions.get("test_shorthand", False)):
        fans = [(0x0000, "fan_0000", "Fan 0000"), (0xFFFF, "fan_ffff", "Fan FFFF")]
    else:
        fans = [(0x1234, "supply_fan", "Supply Fan"), (0x2345, "extract_fan", "Extract Fan")]
    combined = not learn_only and enabled(substitutions.get("test_combined", True))
    expected_ids = {name for _, name, _ in fans} | ({"ventilation"} if combined else set())
    assert ids(config, "fan") == expected_ids
    assert {str(item["id"]) for item in config["button"] if str(item.get("id", "")).endswith("_synchronize")} == {
        f"{name}_synchronize" for _, name, _ in fans
    }

    speed_count = substitutions.get("fan_speed_count", 6)
    direction_out = substitutions.get("fan_direction_out", "FORWARD")
    direction_in = substitutions.get("fan_direction_in", "REVERSE")
    commands = {name: substitutions.get(f"fan_cmd_{name}", default) for name, default in {
        "on": 0x0A, "off": 0x0D, "out_plus": 0x0B, "out_minus": 0x0C,
        "in_plus": 0x0E, "in_minus": 0x0F,
    }.items()}
    sync_direction = substitutions.get("fan_sync_direction", "out")
    sync_min = substitutions.get("fan_sync_endpoint", "min") == "min"
    sync_command = commands[f"{sync_direction}_{'minus' if sync_min else 'plus'}"]
    boot = next(hook for hook in config["esphome"]["on_boot"] if hook["priority"] == -100)["then"][0]["lambda"].value
    assert f"static_assert(fan::FanDirection::{direction_out} != fan::FanDirection::{direction_in});" in boot
    assert boot.rstrip().endswith("id(fan433_ready) = true;")
    for address, name, label in fans:
        fan = entity(config, "fan", name)
        assert fan["name"] == label and fan["has_direction"]
        assert fan["speed_count"] == speed_count
        assert fan["restore_mode"] == substitutions.get("fan_restore_mode", "RESTORE_DEFAULT_OFF")
        action = fan["on_state"][0]["then"][0]["if"]
        assert action["condition"]["lambda"].value == "return id(fan433_ready);"
        transmit = action["then"][1]["if"]
        assert transmit["condition"]["lambda"].value == (
            "return !id(fan433_batch_active) && !id(fan433_command_queue).empty() && !id(fan433_transmit_active);"
        )
        assert str(transmit["then"][0]["script.execute"]["id"]) == "fan433_transmit_queue"
        body = action["then"][0]["lambda"].value
        synchronize = entity(config, "button", f"{name}_synchronize")
        assert synchronize["name"] == f"{label} Synchronize"
        assert synchronize["entity_category"] == "config"
        sync = synchronize["on_press"][0]["then"][0]["lambda"].value
        for code in (body, sync, boot):
            assert f"const uint16_t address = 0x{address:04X};" in code
            assert f"std::min({speed_count}, id({name}).speed)" in code
            assert f"id({name}).direction == fan::FanDirection::{direction_out}" in code
        for code in (body, sync):
            assert f"const bool target_on = id({name}).state;" in code
            assert f"const uint8_t plus_command = target_out ? {commands['out_plus']} : {commands['in_plus']};" in code
            assert f"const uint8_t minus_command = target_out ? {commands['out_minus']} : {commands['in_minus']};" in code
            assert "else { enqueue(plus_command); enqueue(minus_command); }" in code
        assert f"if (physical_on) enqueue({commands['off']});" in body
        assert f"if (!physical_on) enqueue({commands['on']});" in body
        assert f"enqueue({commands['on']});" in sync
        assert f"for (int i = 0; i < {substitutions.get('fan_sync_saturation_count', 6)}; i++) enqueue({sync_command});" in sync
        assert f"const bool anchor_out = {'true' if sync_direction == 'out' else 'false'};" in sync
        assert f"const int anchor_speed = {1 if sync_min else speed_count};" in sync
        assert f"if (!target_on) enqueue({commands['off']});" in sync

    if combined:
        aggregate = entity(config, "fan", "ventilation")
        assert aggregate["name"] == "Ventilation" and not aggregate["has_direction"]
        assert aggregate["speed_count"] == speed_count
        body = aggregate["on_state"][0]["then"][0]["if"]["then"][0]["lambda"].value
        assert "const bool target_on = id(ventilation).state;" in body
        assert body.index("id(fan433_batch_active) = true;") < body.index("auto call =")
        assert body.endswith("id(fan433_batch_active) = false;")
        calls = body.split("  auto call = ")[1:]
        assert len(calls) == len(fans)
        for (_, name, _), direction, call in zip(fans, (direction_in, direction_out), calls):
            assert call.startswith(f"id({name}).make_call();")
            assert "call.set_state(target_on);" in call and "call.set_speed(target_speed);" in call
            assert f"call.set_direction(fan::FanDirection::{direction});" in call

    transmitter = entity(config, "remote_transmitter", "radio_transmitter")
    assert transmitter["non_blocking"]
    complete = transmitter["on_complete"]["then"]
    pause_ms = int(substitutions.get("fan_command_pause", "100ms").removesuffix("ms"))
    assert next(item["delay"] for item in complete if "delay" in item).total_milliseconds == pause_ms
    assert "queue.erase(queue.begin());" in complete[1]["lambda"].value
    assert complete[3]["lambda"].value == "id(fan433_transmit_active) = false;"
    transmit = entity(config, "script", "fan433_transmit_queue")["then"][0]["if"]["then"][1]["remote_transmitter.transmit_raw"]
    assert str(transmit["transmitter_id"]) == "radio_transmitter"
    assert transmit["repeat"]["times"] == substitutions.get("fan_repeat_count", 4)
    assert transmit["repeat"]["wait_time"].total_microseconds == substitutions.get("fan_gap_us", 11900)
    assert f"const uint16_t short_us = {substitutions.get('fan_short_us', 400)};" in transmit["code"].value
    assert f"const uint16_t long_us = {substitutions.get('fan_long_us', 1200)};" in transmit["code"].value
    backend = "cc1101" if substitutions.get("test_radio_profile") == "esp32dev_cc1101" else "sx127x"
    assert "radio_transceiver" in ids(config, backend)
    for domain in ("fan", "button"):
        for item in config.get(domain, []):
            assert "${" not in str(item) and "<%" not in str(item)


def check(config, contract, substitutions):
    requirements = config["substitutions"]["esphome_requirements"]
    assert isinstance(requirements, list) and requirements
    required = max(cv.Version.parse(item["version"]) for item in requirements)
    assert config["esphome"]["min_version"] == str(required), "min_version must be the highest requirement"
    assert any(item["source"] == "esphome-lib.base" for item in requirements)
    uptime = entity(config, "sensor", "mcu_uptime")
    assert any(item["source"] == "sensor.device_class.uptime" for item in requirements) == (uptime["type"] == "timestamp")
    if "expected_min_version" in substitutions:
        assert config["esphome"]["min_version"] == substitutions["expected_min_version"]
    replay = "mcu_replay_boot_logs"
    if contract == "boot-logs":
        assert config["esphome"]["min_version"] == "2026.11.0"
        logger = config["logger"]
        assert logger["boot_log_buffer_size"] == 2048
        assert logger["level"] == substitutions.get("log_level", "INFO")
        assert logger["boot_log_level"] == ("ERROR" if logger["level"] == "ERROR" else "WARN")
        button = entity(config, "button", replay)
        assert button["name"] == "Replay Boot Logs" and button["entity_category"] == "diagnostic"
        action, = button["on_press"][0]["then"]
        assert "logger.replay_boot_logs" in action
        if "esp8266" in config:
            assert logger["baud_rate"] == 0
            assert entity(config, "uart", "serial_uart")["baud_rate"] == 115200
        if "bk72xx" in config:
            assert config["uart"][0]["baud_rate"] == 4800
        return
    if contract in ("earu", "inherited-logger", "serial-bridge", "relay-cycle"):
        assert replay not in ids(config, "button")
        assert not config["logger"].get("boot_log_buffer_size")
    if contract == "versions":
        return
    if contract.removeprefix("bench-") in ("android-tv-remote", "esp32-cam"):
        bench = contract.startswith("bench-")
        assert config["esphome"]["name"] == contract
        assert uptime["type"] == ("seconds" if bench else "timestamp")
        assert ("ha_time" in ids(config, "time")) == (not bench)
        assert any(item["platform"] == "esphome" for item in config["ota"])
        actions = {a["action"] for a in config["api"].get("actions", [])}
        if contract.endswith("android-tv-remote"):
            controller = config["ble_keyboard_remote"]
            assert ("bench" in controller) == bench
            assert actions == ({"send_channel", "burst"} if bench else {"send_channel"})
            buttons = {b["name"] for b in config["button"]}
            assert {"Pair TV", "Unpair TV", "OK", "Connect", "Digit 0"} <= buttons
            assert ("Reset Keys Sent" in buttons) == bench
            if bench:
                assert controller["bench"]["keys_sent"]["name"] == "Keys Sent"
                assert controller["bench"]["keys_not_sent"]["name"] == "Keys Not Sent"
        else:
            camera = config["gc2145_camera"]
            assert ("bench" in camera) == bench
            assert actions == ({"measure_brightness", "brightness_result", "large_still"} if bench else set())
            assert camera["auto_exposure"]["name"] == "Auto Exposure"
            assert {(s["port"], s["mode"]) for s in config["esp32_camera_web_server"]} == {
                (8080, "STREAM"), (8081, "SNAPSHOT")}
            if bench:
                assert camera["bench"]["settled"]["name"] == "Settled"
        return
    if contract == "relay-cycle":
        switch = entity(config, "switch", "channel1_power_relay")
        assert switch["restore_mode"] == "RESTORE_DEFAULT_OFF" and "restore_state" not in switch
        local = substitutions.get("control_mode", "local") == "local"
        check_cycles(config, {"channel1": "Reboot Relay"} if local else {})
        return
    if contract == "relay-rtc":
        if "test_valve_rtc" in substitutions:
            switch = entity(config, "switch", "valve_output_switch")
            light = entity(config, "light", "channel1_control_light")
            assert light["restore_mode"] == "RESTORE_DEFAULT_OFF" and "restore_state" not in light
            check_cycles(config, {})
        else:
            prefix = "relay" if "bk72xx" in config else "sbr4"
            switch = entity(config, "switch", f"{prefix}_power_relay")
            check_cycles(config, {prefix: "Reboot Socket" if prefix == "relay" else "Reboot Relay"})
        assert config["esphome"]["min_version"] == "2026.11.0"
        assert "restore_mode" not in switch and switch["initial_state"] is False
        assert switch["restore_state"] == {"state": "KEEP", "storage": "rtc"}
        return
    if contract == "socket-cycle":
        check_cycles(config, {"relay": "Reboot Socket"})
        check_socket(config)
        return
    if contract == "bl0937-defaults":
        assert "bl0937_beken" not in config
        check_bl0937(config, (775, 0.00104, 1), 30)
        return
    if contract == "dry-relay-cycle-only":
        check_cycles(config, {"relay_1": "Reboot Relay 1"}, {"relay_1": 9000})
        check_cycle_group(config, "dry_relays", ["relay_1"])
        for i in (1, 2):
            assert entity(config, "switch", f"relay_{i}_power_relay")["name"] == f"Relay {i}"
        return
    if contract == "dry-relay-cycles":
        selected = config["substitutions"]["test_channels"]
        names = {p: n for i, p, n in [(2, "relay_2", "Reboot Lamp"), (3, "relay_3", "Restart Internet")] if i in selected}
        check_cycles(config, names, {"relay_2": 10000})
        check_cycle_group(config, "dry_relays", names)
        assert "relay_1_power_output" in ids(config, "output")
        if 1 in selected:
            assert "relay_1_power_state" not in ids(config, "binary_sensor")
        master = entity(config, "binary_sensor", "master_switch")["on_click"][0]["then"]
        active = [f"relay_{i}" for i in selected if i != 1]
        assert bool(master) == bool(active)
        if active:
            check_master(master[0]["if"], active)
        return
    if contract == "kincony-roles":
        check_cycles(config, {"r6": "Reboot Router"})
        check_cycle_group(config, "kincony_kc868_a6_relays", ["r6"])
        assert entity(config, "switch", "router_switch")["restore_mode"] == "RESTORE_DEFAULT_OFF"
        return
    if contract == "waveshare-roles":
        names = {"waveshare_8di8ro_relay_3": "Reboot Relay 3", "waveshare_8di8ro_relay_8": "Reboot Server"}
        check_cycles(config, names, {"waveshare_8di8ro_relay_8": 7000})
        check_cycle_group(config, "waveshare_8di8ro_relays", names)
        assert entity(config, "switch", "waveshare_8di8ro_relay_8")["restore_mode"] == "ALWAYS_OFF"
        return
    if contract == "ct2":
        check_ct2(config, substitutions)
        return
    if contract == "strip4":
        check_strip4(config, substitutions)
        return
    if contract == "strip3x2-selected":
        active = ["socket_1_2", "socket_5_6"]
        for prefix, name in zip(active, ("Android Box", "Serial Bridge")):
            assert entity(config, "switch", f"{prefix}_power_relay")["name"] == name
        for prefix in ("socket_3_4", "relay_usb"):
            assert f"{prefix}_power_output" in ids(config, "output")
            assert f"{prefix}_power_state" not in ids(config, "binary_sensor")
            assert f"{prefix}_power_relay" not in ids(config, "switch")
        check_relay_group(config, "strip_power", active, "power_status", "status_led")
        check_strip_cycles(config, active)
        return
    if contract == "strip4-roles":
        assert config["bk72xx"]["board"] == "t1-u"
        assert entity(config, "light", "socket_1_control_light")["name"] == "Android Box"
        assert "socket_2_power_state" not in ids(config, "binary_sensor")
        valve = entity(config, "valve", "socket_4_control_valve")
        assert valve["name"] == "Socket 4" and valve["device_class"] == "water"
        assert entity(config, "switch", "usb_supply")["name"] == "USB"
        active = ["socket_1", "socket_3", "socket_4", "relay_usb"]
        check_relay_group(config, "strip_power", active, "power_status", "status_led")
        cycles = {"socket_3": "Reboot Serial Bridge", "relay_usb": "Reboot USB"}
        check_cycles(config, cycles, {"relay_usb": 8000})
        check_cycle_group(config, "strip_power", cycles)
        return
    if contract == "strip3x2":
        assert config["bk72xx"]["board"] == "cb2s"
        relays = ["socket_1_2", "socket_3_4", "socket_5_6", "relay_usb"]
        check_relay_group(config, "strip_power", relays, "power_status", "status_led")
        check_strip_cycles(config, relays)
        for relay, pin in zip(relays, (6, 7, 8, 26)):
            assert entity(config, "output", f"{relay}_power_output")["pin"]["number"] == pin
            assert entity(config, "switch", f"{relay}_power_relay")["restore_mode"] == "RESTORE_DEFAULT_OFF"
        assert entity(config, "output", "led_output")["pin"]["number"] == 10
        assert entity(config, "output", "led_output")["inverted"]
        button = next(s for s in config["binary_sensor"] if s["platform"] == "gpio")
        assert button["pin"]["number"] == 11 and button["pin"]["inverted"] and button["pin"]["mode"]["pullup"]
        assert str(button["on_press"][0]["then"][0]["script.execute"]["id"]) == "strip_power_toggle"
        assert config["web_server"]["version"] == 3
        return
    if contract == "relay-groups":
        check_relay_group(config, "first", ["r1"], "first_power_status", "first_led")
        check_relay_group(config, "second", ["r2", "r1"], "custom_status", "second_led")
        check_cycles(config, {"r1": "Restart One", "r2": "Restart Two"})
        check_cycle_group(config, "first", ["r1"])
        check_cycle_group(config, "second", ["r2", "r1"], "Restart Second")
        assert entity(config, "binary_sensor", "custom_status")["name"] == "Second Power"
        return
    if contract in ("ct16", "ct16-virtual-uart"):
        check_ct16(config, substitutions, virtual=contract == "ct16-virtual-uart")
        return
    if contract == "dehumidifier":
        check_dehumidifier(config)
        return
    if contract == "fan-power-sync":
        assert not check_fan_power(config, "first_fan", "first_power", "return true;")
        assert len(check_fan_power(config, "second_fan", "second_power", "return false;")) == 1
        first = entity(config, "fan", "first_fan")
        second = entity(config, "fan", "second_fan")
        assert first["name"] == "" and first["speed_count"] == 2 and not first["has_oscillating"]
        assert first["restore_mode"] == "RESTORE_DEFAULT_OFF"
        assert second["name"] == "Extract" and second["speed_count"] == 3 and second["has_oscillating"]
        assert second["restore_mode"] == "ALWAYS_OFF"
        return
    if contract == "rf-receiver":
        if not enabled(substitutions.get("receiver_enabled", True)):
            assert "remote_receiver" not in config
            return
        receivers = config["remote_receiver"]
        receiver = receivers[0] if isinstance(receivers, list) else receivers
        expected = 4000 if "esp32" in config else 16000
        if substitutions.get("receiver_buffer") == "8kb":
            expected = 8000
        assert receiver["buffer_size"] == expected
        return
    if contract == "ceiling-light-v2":
        chip = config["substitutions"]["chip"]
        is_cbu = chip == "cbu"
        platform = "bk72xx" if is_cbu else "ln882x"
        assert config[platform]["board"] == ("cbu" if is_cbu else "wl2h-u")
        assert ("ln882x" if is_cbu else "bk72xx") not in config
        channels = ("red", "green", "blue", "cold", "warm")
        expected_pins = (8, 7, 6, 26, 24) if is_cbu else (7, 10, 11, 12, 19)
        assert len(config["output"]) == 5
        for timer, (channel, pin) in enumerate(zip(channels, expected_pins)):
            output = entity(config, "output", f"out_{channel}")
            assert output["platform"] == ("libretiny_pwm" if is_cbu else "ln882h_pwm")
            assert output["pin"]["number"] == pin and not output["pin"]["inverted"]
            assert output["frequency"] == (5000 if is_cbu else 4000)
            assert output.get("max_power", 1) == 1
            assert ("timer" not in output) if is_cbu else (output["timer"] == timer)
        light = entity(config, "light", "main_light")
        assert light["platform"] == "rgbww" and light["name"] == ""
        assert light["constant_brightness"] and light["color_interlock"]
        for role, channel in zip(("red", "green", "blue", "cold_white", "warm_white"), channels):
            assert str(light[role]) == f"out_{channel}"
        has_ln882h_pwm = any(
            "ln882h_pwm" in source.get("components", [])
            for source in config.get("external_components", [])
        )
        assert has_ln882h_pwm != is_cbu, "Only the WL2H profile should load the external LN882H PWM driver"
        return
    if contract == "version-composition":
        sources = [item["source"] for item in requirements]
        assert sources.count("fixture.repeated") == 2
        assert "fixture.first" in sources and "fixture.second" in sources
        assert ("fixture.optional" in sources) == enabled(substitutions.get("test_optional", False))
        assert config["esphome"]["min_version"] == substitutions.get("expected_min_version", "2026.10.0")
        return
    if "esp32" in config:
        assert "<esp_ota_ops.h>" in config["esphome"]["includes"]
    if contract in ("offline", "offline-clock"):
        assert not {"wifi", "ethernet", "network", "api", "ota", "mdns"} & config.keys()
        assert "mcu_status" not in ids(config, "binary_sensor")
        assert not any(clock["platform"] == "homeassistant" for clock in config.get("time", []))
        assert not any("on_time_sync" in clock for clock in config.get("time", []))
        uptime = entity(config, "sensor", "mcu_uptime")
        if contract == "offline-clock":
            assert uptime["type"] == "timestamp"
            assert str(uptime["time_id"]) in ids(config, "time")
        else:
            assert uptime["type"] == "seconds" and "time_id" not in uptime
            assert uptime["device_class"] == "duration" and uptime["unit_of_measurement"] == "s"
        if "tuya" in config:
            assert str(config["tuya"]["time_id"]) == "ha_time"
            assert "ha_time" in ids(config, "time")
        if "channel1_power_output" in ids(config, "output"):
            assert "channel1_control_on" in ids(config, "script")
    elif contract == "networking-single":
        assert ("wifi" in config) != ("ethernet" in config)
        ethernet = "ethernet" in config
        api_enabled = enabled(substitutions.get("test_api", True))
        assert config["esphome"]["min_version"] == "2026.10.0"
        info = next(sensor for sensor in config["text_sensor"] if sensor["platform"] == ("ethernet_info" if ethernet else "wifi_info"))
        assert str(info["mac_address"]["id"]) == "mcu_mac_address"
        ip_id = "mcu_ip_address" if ethernet else "mcu_ip"
        assert str(info["ip_address"]["id"]) == ip_id
        assert ("api" in config) == api_enabled
        assert ("ha_time" in ids(config, "time")) == api_enabled
        assert entity(config, "sensor", "mcu_uptime")["type"] == ("timestamp" if api_enabled else "seconds")
        assert ("ota" in config) == enabled(substitutions.get("test_ota", True))
        assert config["mdns"]["disabled"] != enabled(substitutions.get("test_mdns", True))
        if ethernet and "test_ethernet_on_boot" in substitutions:
            assert config["ethernet"]["enable_on_boot"] == enabled(substitutions["test_ethernet_on_boot"])
    elif contract in ("networking", "networking-appliance"):
        interfaces = config["substitutions"]["test_interfaces"]
        assert [item["interface"] for item in config["network"]["priority"]] == interfaces
        assert {"wifi", "ethernet"} <= config.keys()
        assert config["esphome"]["min_version"] == "2026.10.0"
        api_enabled = enabled(substitutions.get("test_api", True))
        assert ("api" in config) == api_enabled
        if api_enabled:
            assert str(config["api"]["id"]) == "hapi"
            assert config["api"]["reboot_timeout"].total_milliseconds == 0
            assert substitutions.get("test_clock_id", "ha_time") in ids(config, "time")
        else:
            assert not any(clock["platform"] == "homeassistant" for clock in config.get("time", []))
        assert ("ota" in config) == enabled(substitutions.get("test_ota", True))
        assert config["mdns"]["disabled"] != enabled(substitutions.get("test_mdns", True))
        assert config["wifi"]["enable_on_boot"] == enabled(substitutions.get("test_wifi_on_boot", True))
        assert config["ethernet"]["enable_on_boot"] == enabled(substitutions.get("test_ethernet_on_boot", True))
        assert config["wifi"]["reboot_timeout"].total_milliseconds == 0
        assert "mcu_status" in ids(config, "binary_sensor")
        uptime = entity(config, "sensor", "mcu_uptime")
        assert uptime["type"] == ("timestamp" if api_enabled else "seconds")
        diagnostic_ids = set()
        for sensor in config["text_sensor"]:
            if sensor["platform"] in ("wifi_info", "ethernet_info"):
                prefix = "wifi" if sensor["platform"] == "wifi_info" else "ethernet"
                for key in ("ip_address", "mac_address"):
                    name = str(sensor[key]["id"])
                    assert name == f"mcu_{prefix}_{key}" and name not in diagnostic_ids
                    diagnostic_ids.add(name)
        assert len(diagnostic_ids) == 4
        if contract == "networking-appliance":
            if substitutions.get("test_appliance") == "heltec-hri-485x":
                assert config["ethernet"]["type"] == "RTL8201"
                assert config["ethernet"]["clk"]["pin"] == 17
                if api_enabled:
                    assert "on_client_connected" in config["api"]
            else:
                assert config["ethernet"]["type"] == "W5500"
                assert config["ethernet"]["clk_pin"] == 15
                clock = entity(config, "time", substitutions.get("test_clock_id", "ha_time"))
                action = clock["on_time_sync"][0]["then"][0]["pcf85063.write_time"]
                assert str(action["id"]) == "waveshare_8di8ro_rtc"
    elif contract == "fan433":
        check_fan433(config, substitutions)
    elif contract == "esp8266-relay-pin":
        pin = entity(config, "output", "channel1_power_output")["pin"]
        assert pin["number"] == 4 and pin["mode"]["output"]
        assert not pin["inverted"] and not pin["allow_other_uses"]
        assert not {"drive_strength", "ignore_strapping_warning", "ignore_pin_validation_error"} & pin.keys()
    elif contract == "pins":
        platform = config["substitutions"]["firmware_platform"]
        assert platform == CORE.target_platform
        esp32 = platform == "esp32"
        output = entity(config, "output", "pin_test_output")["pin"]
        input_pin = entity(config, "binary_sensor", "pin_test_input")["pin"]
        input_copy = entity(config, "binary_sensor", "pin_test_input_copy")["pin"]
        assert output["inverted"] and not output["allow_other_uses"]
        assert output["mode"]["output"] and output["mode"]["open_drain"]
        assert not output["mode"]["input"] and not output["mode"]["pullup"]
        assert input_pin["number"] == input_copy["number"]
        for pin in (input_pin, input_copy):
            assert pin["mode"]["input"] and pin["mode"]["pullup"]
            assert pin["allow_other_uses"] and not pin["inverted"]
            assert not pin["mode"]["output"] and not pin["mode"]["pulldown"]
        special = {"drive_strength", "ignore_strapping_warning", "ignore_pin_validation_error"}
        for pin in (output, input_pin, input_copy):
            assert (special & pin.keys()) == (special if esp32 else set())
        if esp32:
            assert output["drive_strength"] == 40
            assert input_pin["drive_strength"] == 20
            assert not output["ignore_pin_validation_error"]
            assert output["ignore_strapping_warning"] == enabled(substitutions.get("ignore_strapping", False))
        number = config["substitutions"]["number_pin"]
        assert set(number) == ({"number", "ignore_strapping_warning"} if esp32 else {"number"})
        if esp32:
            assert enabled(number["ignore_strapping_warning"]) == enabled(substitutions.get("ignore_strapping", False))
        uart = entity(config, "uart", "pin_test_uart")
        token = path_context.set(["substitutions", "number_pin"])
        try:
            assert pins.internal_gpio_output_pin_number(number) == uart["tx_pin"]["number"]
        finally:
            path_context.reset(token)
    elif contract == "disabled-basic":
        check_cycles(config, {})
        assert "sbr4_power_output" in ids(config, "output")
        assert "sbr4_power_state" not in ids(config, "binary_sensor")
        assert "sbr4_primary_toggle" not in ids(config, "script")
        assert "sbr4_magic_switch_dnd" not in ids(config, "switch")
        assert "magic_switch" not in config
    elif contract == "enabled-basic":
        check_cycles(config, {"sbr4": "Reboot Relay"} if substitutions.get("role", "switch") == "switch" else {})
        assert "sbr4_primary_toggle" in ids(config, "script")
        assert "sbr4_magic_switch_dnd" in ids(config, "switch")
        magic = entity(config, "magic_switch", "sbr4_magic_switch")
        assert magic["pin"]["number"] == 5
        action = magic["on_switch"]["then"][0]["if"]
        assert str(action["condition"]["switch.is_off"]["id"]) == "sbr4_magic_switch_dnd"
        assert str(action["then"][0]["script.execute"]["id"]) == "sbr4_primary_toggle"
        hook = entity(config, "script", "sbr4_after_power_change")
        mask = next(item["magic_switch.mask"] for item in hook["then"] if "magic_switch.mask" in item)
        assert str(mask["id"]) == "sbr4_magic_switch"
        assert mask["duration"].total_milliseconds == 500
    elif contract == "two-relay":
        first = enabled(substitutions.get("first_enabled", False))
        second = enabled(substitutions.get("second_enabled", True))
        assert {"relay_1_power_output", "relay_2_power_output"} <= ids(config, "output")
        for index, active in ((1, first), (2, second)):
            prefix = f"relay_{index}"
            assert (f"{prefix}_power_state" in ids(config, "binary_sensor")) == active
            assert (f"{prefix}_power_on" in ids(config, "script")) == active
        assert ("master_switch" in ids(config, "binary_sensor")) == (first or second)
        prefixes = [f"relay_{i}" for i, active in ((1, first), (2, second)) if active]
        names = {p: f"Reboot Relay {p[-1]}" for p in prefixes} if substitutions.get("role", "switch") == "switch" else {}
        check_cycles(config, names)
        check_cycle_group(config, "dry_relays", names)
        if first or second:
            action = entity(config, "binary_sensor", "master_switch")["on_click"][0]["then"][0]["if"]
            check_master(action, prefixes)
    elif contract == "radio-frequency":
        assert entity(config, "sx127x", "radio_transceiver")["frequency"] == 868350000
    elif contract == "wmbus":
        check_wmbus(config, substitutions)
    elif contract == "vevor":
        check_vevor(config, substitutions)
    elif contract in ("lcd-backlight", "lcd-backlight-custom"):
        custom = contract == "lcd-backlight-custom"
        light_id = "panel_light" if custom else "waveshare_lcd7b_backlight"
        backlight = entity(config, "light", light_id)
        assert str(config["early_backlight"]["light_id"]) == light_id
        assert backlight["restore_mode"] == ("RESTORE_DEFAULT_OFF" if custom else "RESTORE_DEFAULT_ON")
        assert backlight["default_transition_length"].total_milliseconds == 250
        assert config["esphome"]["min_version"] == "2026.10.0"
        if cv.Version.parse(__version__) >= cv.Version(2026, 12, 0):
            assert backlight["write_on_setup"]
        else:
            assert "write_on_setup" not in backlight
    elif contract == "earu":
        temperature = entity(config, "sensor", "temperature")
        assert temperature["platform"] == "adc" and temperature["pin"]["number"] == 23
        assert entity(config, "sensor", "mcu_temperature")["platform"] == "internal_temperature"
        assert temperature["update_interval"].total_milliseconds == 1000
        assert not temperature["raw"]
        sample, average = temperature["filters"]
        assert sample["lambda"].value == "return id(raw_temperature);"
        assert average["throttle_average"].total_milliseconds == 10000
        convert, trip = temperature["on_raw_value"][0]["then"]
        assert "id(raw_temperature) = celsius;" in convert["lambda"].value
        assert "celsius > id(max_temperature).state" in convert["lambda"].value
        assert str(trip["if"]["then"][0]["switch.turn_on"]["id"]) == "maintenance"
        limit = entity(config, "number", "max_temperature")
        assert limit["restore_value"] and limit["initial_value"] == 100
        meter = next(item for item in config["sensor"] if item["platform"] == "bl0942")
        assert meter["update_interval"].total_milliseconds == 1000
        assert meter["energy"]["unit_of_measurement"] == "kWh"
        assert config["uart"][0]["baud_rate"] == 4800
        from esphome.components.libretiny import ARDUINO_VERSIONS

        assert config["bk72xx"]["framework"]["version"] == str(ARDUINO_VERSIONS["recommended"][0])
        assert "custom_versions.beken-bdk" not in config["esphome"].get("platformio_options", {})
        assert "bk72xx_wifi_diagnostics" not in config
        assert config["wifi"]["power_save_mode"] == "NONE"
        assert config["wifi"]["reboot_timeout"].total_milliseconds == 0
        assert config["api"]["reboot_timeout"].total_milliseconds == 0
    elif contract.startswith("wifi-"):
        network = config["wifi"]["networks"][0]
        expected = {
            "wifi-explicit": ("test-network", "test-password"),
            "wifi-open": ("open-network", ""),
            "wifi-ssid": ("explicit-network", "fallback-password"),
            "wifi-password": ("fallback-network", "explicit-password"),
        }[contract]
        assert (network["ssid"], network["password"]) == expected
    elif contract == "inherited-logger":
        assert config["logger"]["level"] == "WARN"
        assert config["logger"]["baud_rate"] == 0
    elif contract == "thermostat-716":
        uart = entity(config, "uart", "tuya_uart")
        for key, default in (("tx_pin", "GPIO0"), ("rx_pin", "GPIO1")):
            assert uart[key]["number"] == int(substitutions.get(f"uart_{key}", default).removeprefix("GPIO"))
        assert uart["baud_rate"] == int(substitutions.get("uart_baud_rate", 38400))
        assert config["logger"]["baud_rate"] == 0
        adapter = config["tuya_716_uart"]
        assert str(adapter["uart_id"]) == str(entity(config, "text_sensor", "tuya_product_info")["uart_id"]) == "tuya_uart"
        assert str(config["tuya"]["uart_id"]) == str(adapter["id"]) == "thermostat_protocol"
        assert str(adapter["tuya_id"]) == str(config["tuya"]["id"]) == "thermostat_mcu"
        assert str(config["tuya"]["time_id"]) == "ha_time"
        assert entity(config, "time", "ha_time")["platform"] == "homeassistant"
        if cv.Version.parse(__version__) >= cv.Version(2026, 11, 0):
            assert config["tuya"]["force_time_sync"] is True
        else:
            assert "force_time_sync" not in config["tuya"]
        weather = substitutions.get("weather_entity")
        temp = substitutions.get("weather_temperature_entity")
        humidity = substitutions.get("weather_humidity_entity")
        for domain, key, source, attribute in (
            ("text_sensor", "weather_condition", weather, None),
            ("text_sensor", "outdoor_unit", temp or weather, "unit_of_measurement" if temp else "temperature_unit"),
            ("sensor", "outdoor_temperature", temp or weather, None if temp else "temperature"),
            ("sensor", "outdoor_humidity", humidity or weather, None if humidity else "humidity"),
        ):
            name = f"thermostat_{key}"
            if not weather:
                assert name not in ids(config, domain)
                continue
            item = entity(config, domain, name)
            assert item["platform"] == "homeassistant" and item["internal"]
            assert item["entity_id"] == source and item.get("attribute") == attribute
        settings = config["tuya_716_settings"]
        assert str(settings["tuya_id"]) == "thermostat_mcu"
        assert str(settings["uart_id"]) == "tuya_uart"
        for group, count in (("workday", 6), ("weekend", 2)):
            for i in range(1, count + 1):
                for field in ("time", "temperature"):
                    key = f"{group}_{i}_{field}"
                    item = settings[key]
                    assert str(item["id"]) == f"thermostat_{key}"
                    assert item["entity_category"] == "config" and item["disabled_by_default"]
        for key in ("night_mode", "night_mode_start", "night_mode_end", "night_mode_delay", "backlight_brightness"):
            assert settings[key]["entity_category"] == "config" and not settings[key]["disabled_by_default"]
        assert all(item.get("sensor_datapoint") not in (30, 106, 116) for item in config["text_sensor"])
        assert not any("Raw" in item["name"] for item in config["text_sensor"] if "name" in item)
    elif contract == "serial-bridge":
        assert config["esp8266"]["board"] == "esp07"
        assert config["logger"]["baud_rate"] == 0
        assert config["api"]["reboot_timeout"].total_milliseconds == 0
        assert config["wifi"]["reboot_timeout"].total_milliseconds == 0
        assert any(item["platform"] == "esphome" for item in config["ota"])
        assert entity(config, "time", "ha_time")["platform"] == "homeassistant"
        uptime = entity(config, "sensor", "mcu_uptime")
        assert uptime["type"] == "timestamp"
        assert uptime["device_class"] == "uptime"
        assert str(uptime["time_id"]) == "ha_time"
        uart = entity(config, "uart", "serial_uart")
        assert (uart["tx_pin"]["number"], uart["rx_pin"]["number"]) == (1, 3)
        assert uart["baud_rate"] == int(substitutions.get("uart_baud_rate", 115200))
        assert (uart["data_bits"], uart["parity"], uart["stop_bits"]) == (8, "NONE", 1)
        server = entity(config, "uart_tcp", "serial_bridge")
        assert server["role"] == "server"
        assert "stream_server" not in config and "external_components" not in config
        assert config["esp8266"]["toolchain"] == "arduino"
        assert str(server["uart_id"]) == "serial_uart"
        assert server["port"] == int(substitutions.get("tcp_port", 6638))
        timeout = substitutions.get("tcp_idle_timeout", "0s")
        requested = timeout != "0s"
        assert any(item["source"] == "uart_tcp.timeout" for item in requirements) == requested
        assert config["esphome"]["min_version"] == ("2026.12.0" if requested else "2026.10.0")
        if cv.Version.parse(__version__) >= cv.Version(2026, 12, 0):
            assert server["timeout"] == cv.positive_time_period_milliseconds(timeout)
        else:
            assert "timeout" not in server
    elif contract.startswith("serial-logger-"):
        expected = {
            "serial-logger-esp07": (0, "UART0"),
            "serial-logger-cn105": (0, "UART0"),
            "serial-logger-esp12ef": (0, "UART0"),
            "serial-logger-beken": (115200, "DEFAULT"),
            "serial-logger-hri4853": (0, "UART0"),
        }[contract]
        assert (config["logger"]["baud_rate"], config["logger"]["hardware_uart"]) == expected
        if contract == "serial-logger-cn105":
            hub = config["mitsubishi_cn105"]
            assert str(hub["id"]) == "hp_protocol"
            assert str(hub["uart_id"]) == "HP_UART"
            assert hub["update_interval"].total_milliseconds == 2000
            assert hub["telemetry_request_min_interval"].total_milliseconds == 2000
            climate = entity(config, "climate", "hp")
            assert climate["name"] == "Heat Pump"
            assert str(climate["mitsubishi_cn105_id"]) == "hp_protocol"
            remote = entity(config, "sensor", "remote_temperature")
            action = remote["on_value"][0]["then"][1]["mitsubishi_cn105.set_remote_temperature"]
            assert str(action["id"]) == "hp_protocol"
            fallback = config["interval"][0]["then"][0]["if"]["then"][1]
            assert str(fallback["mitsubishi_cn105.clear_remote_temperature"]["id"]) == "hp_protocol"
        if contract == "serial-logger-beken":
            uart = entity(config, "uart", "tuya_uart")
            assert uart["tx_pin"]["number"] == 11
            assert uart["rx_pin"]["number"] == 10
    else:
        raise AssertionError(f"Unknown contract: {contract}")


if __name__ == "__main__":
    CORE.config_path = Path(sys.argv[1]).resolve()
    substitutions = json.loads(sys.argv[3])
    config = read_config({key: str(value) for key, value in substitutions.items()})
    assert config is not None, "ESPHome configuration failed"
    check(config, sys.argv[2], substitutions)
    print(f"PASS resolved contract: {sys.argv[2]}")
