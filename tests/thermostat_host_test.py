"""Exercise the Model 716 UART adapter and YAML lambdas under sanitizers."""

import os
from pathlib import Path
import subprocess
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]


def main():
    config = yaml.load((ROOT / "devices/tuya-thermostat-716.yaml").read_text(), Loader=yaml.BaseLoader)
    climate = config["climate"][0]
    assert climate["optimistic"] == "false" and climate["restore_mode"] == "NO_RESTORE"
    callbacks = {int(item["sensor_datapoint"]): item["then"]
                 for item in config["tuya"]["on_datapoint_update"]}
    battery = next(item for item in config["sensor"] if item.get("sensor_datapoint") == "107")
    action = next(item for item in config["script"] if item["id"] == "thermostat_update_action")
    bodies = {
        "UPDATE_ACTION": action["then"][0]["lambda"],
        "POWER_FEEDBACK": callbacks[1][0]["lambda"],
        "PRESET_FEEDBACK": callbacks[2][0]["lambda"],
        "VALVE_FEEDBACK": callbacks[36][0]["lambda"],
        "FAULT_FEEDBACK": callbacks[45][0]["lambda"],
        "TARGET_FEEDBACK": callbacks[16][0]["climate.template.publish"]["target_temperature"],
        "FEATURE_FEEDBACK": callbacks[101][0]["text_sensor.template.publish"]["state"],
        "DAYS_FEEDBACK": callbacks[31][0]["text_sensor.template.publish"]["state"],
        "MODE_COMMAND": climate["set_mode_action"][0]["lambda"],
        "PRESET_COMMAND": climate["set_custom_preset_action"][0]["lambda"],
        "TARGET_COMMAND": climate["set_target_temperature_action"][0]["lambda"],
        "BATTERY_FILTER": battery["filters"][0]["lambda"],
    }
    source = r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <functional>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

namespace esphome::tuya {
enum class TuyaDatapointType { RAW, INTEGER };
struct TuyaDatapoint {
  TuyaDatapointType type;
  std::vector<uint8_t> value_raw;
  int value_int = 0;
};
struct Tuya {
  std::map<int, std::function<void(const TuyaDatapoint &)>> listeners;
  std::vector<std::pair<int, std::vector<uint8_t>>> writes;
  void register_listener(int id, std::function<void(const TuyaDatapoint &)> cb) { listeners[id] = cb; }
  void set_raw_datapoint_value(int id, const std::vector<uint8_t> &data) { writes.emplace_back(id, data); }
  std::function<void()> ready;
  void add_on_initialized_callback(std::function<void()> cb) { ready = cb; }
};
}
namespace esphome::uart {
enum class UARTFlushResult { SUCCESS };
struct UARTComponent {
  std::vector<uint8_t> tx, rx;
  virtual void write_array(const uint8_t *p, size_t n) { tx.insert(tx.end(), p, p+n); }
  virtual size_t available() { return rx.size(); }
  virtual bool peek_byte(uint8_t *p) { if (rx.empty()) return false; *p = rx.front(); return true; }
  virtual bool read_array(uint8_t *p, size_t n) {
    if (rx.size() < n) return false;
    std::copy_n(rx.begin(), n, p);
    rx.erase(rx.begin(), rx.begin()+n);
    return true;
  }
  virtual UARTFlushResult flush() { return UARTFlushResult::SUCCESS; }
  virtual void check_logger_conflict() {}
};
}
static uint32_t now_ms = 0;
uint32_t millis() { return now_ms; }
#define ESP_LOGD(...) ((void) 0)
#include "tuya_716_uart.h"
#undef ESP_LOGD

void check_uart() {
  using Bytes = std::vector<uint8_t>;
  esphome::uart::UARTComponent wire;
  esphome::tuya::Tuya hub;
  esphome::tuya_716_uart::ThermostatUART adapter;
  adapter.set_uart_parent(&wire);
  adapter.set_tuya_parent(&hub);
  auto send = [&](const Bytes &bytes) {
    wire.tx.clear();
    adapter.write_array(bytes.data(), 6);
    for (size_t i = 6; i < bytes.size(); ++i) adapter.write_array(&bytes[i], 1);
    return wire.tx;
  };
  auto receive = [&](const Bytes &bytes) {
    assert(adapter.available() == bytes.size());
    Bytes result(bytes.size());
    assert(adapter.peek_byte(result.data()) && result[0] == bytes[0]);
    assert(adapter.read_array(result.data(), 1));
    assert(adapter.read_array(result.data()+1, result.size()-1));
    assert(result == bytes);
  };
  const Bytes heartbeat{0x55,0xaa,0,0,0,0,0xff}, product{0x55,0xaa,0,1,0,0,0};
  const Bytes offline{0x55,0xaa,0,3,0,1,2,5}, online{0x55,0xaa,0,3,0,1,4,7};
  const Bytes query{0x55,0xaa,0,8,0,0,7}, ack{0x55,0xaa,3,3,0,0,5};
  const Bytes control{0x55,0xaa,0,6,0,5,1,1,0,1,1,14};
  auto tick = [&](const Bytes &retry) {
    assert(send(heartbeat) == retry);
    receive({0x55,0xaa,3,0,0,1,1,4});
  };
  tick({});
  assert(send(product) == product && !adapter.available());
  tick(product);
  assert(send({0x55,0xaa,0,2,0,0,1}).empty());
  receive({0x55,0xaa,3,2,0,0,4});
  assert(send(offline).empty());
  assert(send({0x55,0xaa,0,3,0,1,3,6}).empty());
  tick({});
  assert(send(online) == online && !adapter.available());
  tick(online);
  wire.rx = ack;
  receive(ack);
  assert(send(query) == query && !adapter.available());
  assert(send(control) == control);
  wire.tx.clear();
  adapter.update_weather(10, "°C", 85, "sunny");
  assert(wire.tx.empty());
  tick(query);
  wire.rx = {0x55,0xaa,3,7,0,5,1,1,0,1,1,0x12};
  receive(Bytes(wire.rx));
  hub.ready();
  assert(send(offline) == offline);
  assert(send(control) == control);
  tick({});
  std::cout << "PASS thermostat UART startup, retries and control forwarding\n";

  const Bytes poll{0x55,0xaa,3,0x34,0,0,0x36};
  wire.rx = {0x55,0xaa,3};
  assert(!adapter.available());
  wire.rx.assign(poll.begin()+3, poll.end());
  assert(!adapter.available());
  adapter.update_weather(NAN, "°C", 85, "sunny");
  adapter.update_weather(10, "°C", 101, "sunny");
  adapter.update_weather(10, "", 85, "sunny");
  adapter.update_weather(10, "°C", 85, "unavailable");
  assert(wire.tx.empty());
  adapter.update_weather(-3.6f, "°C", 85.2f, "snowy");
  Bytes snow{0x55,0xaa,0,0x34,0,10,1,2,0xff,0xfc,2,1,85,3,1,4,0};
  for (size_t i = 0; i < 16; ++i) snow.back() += snow[i];
  assert(wire.tx == snow);
  wire.tx.clear();
  adapter.update_weather(24.8f, "°F", 85, "snowy");
  assert(wire.tx.empty());
  // An embedded poll in a longer frame, a nonempty 0x34 and a bad checksum must pass through.
  Bytes pass{0x55,0xaa,3,7,0,7,0x55,0xaa,3,0x34,0,0,0x36,0x7c,
             0x55,0xaa,3,0x34,0,1,4,0x3b,0x55,0xaa,3,0x34,0,0,0x37};
  wire.rx = pass;
  receive(pass);
  adapter.update_weather(-4, "°C", 85, "snowy");
  assert(wire.tx.empty());
  wire.rx = pass;
  wire.rx.insert(wire.rx.begin()+14, poll.begin(), poll.end());
  receive(pass);
  adapter.update_weather(-4, "°C", 85, "snowy");
  assert(wire.tx == snow);
  for (auto [state, code] : std::map<std::string,int>{{"clear-night",1},{"cloudy",2},{"fog",0},
                                                       {"hail",5},{"rainy",3},{"snowy",4}}) {
    wire.tx.clear();
    adapter.update_weather(50, "°F", 80, state);
    assert(wire.tx.size()==17 && wire.tx[8]==0 && wire.tx[9]==10 && wire.tx[15]==code);
  }
  wire.rx = {0x55,0xaa,3,7,0,12,1};
  assert(!adapter.available());
  now_ms += 301;
  receive({0x55,0xaa,3,7,0,12,1});
  std::cout << "PASS thermostat weather frames, overrides, validation and repeat requests\n";
}

#include "thermostat_settings_host_test.cpp"

namespace climate {
enum ClimateMode { CLIMATE_MODE_OFF, CLIMATE_MODE_HEAT, CLIMATE_MODE_COOL };
enum ClimateAction { CLIMATE_ACTION_OFF, CLIMATE_ACTION_HEATING, CLIMATE_ACTION_IDLE };
}
using namespace climate;
#define id(value) value

struct Climate {
  ClimateMode mode = CLIMATE_MODE_OFF;
  ClimateAction action = CLIMATE_ACTION_OFF;
  std::string preset;
  void set_mode(ClimateMode value) { mode = value; }
  void set_custom_preset(const char *value) { preset = value; }
  void publish_state() {}
} thermostat;

struct BinarySensor {
  bool state = false, known = false;
  void publish_state(bool value) { state = value; known = true; }
  void invalidate_state() { known = false; }
  bool has_state() const { return known; }
} thermostat_valve_open, thermostat_internal_sensor_fault,
  thermostat_external_sensor_fault, thermostat_low_battery;

struct MCU {
  std::vector<std::tuple<char, int, int>> writes;
  void set_boolean_datapoint_value(int dp, bool value) { writes.emplace_back('b', dp, value); }
  void set_enum_datapoint_value(int dp, int value) { writes.emplace_back('e', dp, value); }
  void set_integer_datapoint_value(int dp, int value) { writes.emplace_back('i', dp, value); }
} thermostat_mcu;

void update_action() { UPDATE_ACTION }
void power_feedback(bool x) { [&]() { POWER_FEEDBACK }(); update_action(); }
void preset_feedback(uint8_t x) { PRESET_FEEDBACK }
void valve_feedback(uint8_t x) { [&]() { VALVE_FEEDBACK }(); update_action(); }
void fault_feedback(uint32_t x) { FAULT_FEEDBACK }
float target_feedback(int x) { TARGET_FEEDBACK }
std::string feature_feedback(uint32_t x) { FEATURE_FEEDBACK }
std::string days_feedback(uint8_t x) { DAYS_FEEDBACK }
void mode_command(ClimateMode x) { MODE_COMMAND }
void preset_command(std::string_view x) { PRESET_COMMAND }
void target_command(float x) { TARGET_COMMAND }
float battery_filter(float x) { BATTERY_FILTER }

int main() {
  check_uart();
  check_settings();
  // MCU feedback must never send a command or synthesize an unreported valve state.
  power_feedback(true);
  assert(!thermostat_valve_open.has_state());
  assert(thermostat.mode == CLIMATE_MODE_HEAT);
  valve_feedback(0);
  assert(thermostat.action == CLIMATE_ACTION_IDLE);
  valve_feedback(1);
  assert(thermostat.action == CLIMATE_ACTION_HEATING);
  power_feedback(false);
  assert(thermostat.action == CLIMATE_ACTION_HEATING); // MCU frost protection can still heat.
  valve_feedback(0);
  assert(thermostat.action == CLIMATE_ACTION_OFF);
  thermostat_valve_open = {};
  valve_feedback(1); // Reverse startup/report ordering.
  power_feedback(true);
  assert(thermostat.action == CLIMATE_ACTION_HEATING);
  valve_feedback(9);
  assert(!thermostat_valve_open.has_state());
  preset_feedback(0);
  assert(thermostat.preset == "Schedule");
  preset_feedback(1);
  preset_feedback(9);
  assert(thermostat.preset == "Manual");
  for (uint32_t mask = 0; mask < 8; ++mask) {
    fault_feedback(mask);
    assert(thermostat_internal_sensor_fault.state == bool(mask & 1));
    assert(thermostat_external_sensor_fault.state == bool(mask & 2));
    assert(thermostat_low_battery.state == bool(mask & 4));
  }
  assert(thermostat_mcu.writes.empty());

  // Commands target only writable datapoints and do not fake confirmation.
  mode_command(CLIMATE_MODE_OFF);
  assert(thermostat.mode == CLIMATE_MODE_HEAT);
  mode_command(CLIMATE_MODE_HEAT);
  mode_command(CLIMATE_MODE_COOL);
  preset_command("Schedule");
  assert(thermostat.preset == "Manual");
  preset_command("Manual");
  preset_command("Unknown");
  target_command(5);
  target_command(21.5f);
  target_command(21.26f);
  target_command(300);
  target_command(4.9f);
  target_command(300.1f);
  target_command(NAN);
  target_command(INFINITY);
  const std::vector<std::tuple<char, int, int>> expected{
    {'b', 1, 0}, {'b', 1, 1}, {'e', 2, 0}, {'e', 2, 1},
    {'i', 16, 50}, {'i', 16, 215}, {'i', 16, 215}, {'i', 16, 3000}
  };
  assert(thermostat_mcu.writes == expected);
  assert(std::fabs(target_feedback(215) - 21.5f) < 0.001f);
  assert(std::fabs(target_feedback(3000) - 300.0f) < 0.001f);
  for (int value = 0; value <= 100; ++value) assert(battery_filter(value) == value);
  assert(std::isnan(battery_filter(101)) && std::isnan(battery_filter(-1)));
  assert(feature_feedback(14593) == "Weekly schedule, Frost protection, Night mode, Calibration, Undocumented flags 13");
  assert(feature_feedback(4) == "Towel rail");
  assert(feature_feedback(0) == "None");
  assert(feature_feedback(0x80002000) == "Undocumented flags 13 31");
  assert(days_feedback(0) == "Workday Mon–Fri, Weekend Sat–Sun");
  assert(days_feedback(1) == "Workday Mon–Sat, Weekend Sun");
  assert(days_feedback(2) == "Workday Mon–Sun, Weekend inactive");
  std::cout << "PASS thermostat commands, feedback ordering, faults, scaling and battery sentinel\n";
}
'''
    for marker, body in bodies.items():
        assert source.count(marker) == 1
        source = source.replace(marker, body)
    with tempfile.TemporaryDirectory(prefix="esphome-thermostat-host-") as temporary:
        binary = Path(temporary) / "thermostat-test"
        for component, header in (("tuya", "tuya"), ("uart", "uart_component"),
                                  ("datetime", "time_entity"), ("number", "number"), ("switch", "switch")):
            stub = binary.parent / "esphome/components" / component / f"{header}.h"
            stub.parent.mkdir(parents=True)
            stub.touch()
        (binary.parent / "esphome/core").mkdir()
        (binary.parent / "esphome/core/log.h").touch()
        (binary.parent / "esphome/core/hal.h").touch()
        subprocess.run([os.environ.get("CXX", "clang++"), "-std=c++17",
                        "-I", temporary, "-I", str(ROOT / "components/tuya_716_uart"),
                        "-I", str(ROOT / "tests"), "-I", str(ROOT / "components/tuya_716_settings"),
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                        "-x", "c++", "-", "-o", str(binary)],
                       input=source, text=True, check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
