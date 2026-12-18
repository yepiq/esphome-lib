"""Exercise the EARU device's actual temperature lambdas without a breaker."""

import os
from pathlib import Path
import subprocess
import tempfile

import yaml


def main():
    device = Path(__file__).resolve().parents[1] / "devices/earu-breaker.yaml"
    config = yaml.load(device.read_text(), Loader=yaml.BaseLoader)
    sensor = next(item for item in config["sensor"] if item.get("id") == "temperature")
    sample, action = sensor["on_raw_value"]
    trip = action["if"]
    assert trip["then"][0] == {"switch.turn_on": "maintenance"}
    bodies = {
        "SAMPLE": sample["lambda"],
        "SHOULD_TRIP": trip["condition"]["lambda"],
        "MESSAGE": trip["then"][1]["lambda"],
        "REPORT": sensor["filters"][0]["lambda"],
    }
    source = r'''
#include <cassert>
#include <cmath>
#include <cstdio>
#include <string>
using std::isnan;
#define id(value) value
#define ESP_LOGE(...) ((void) 0)

struct Pin { int get_pin() const { return 23; } } temperature_pin;
int range_mv = 2400;
int analogReadMaxVoltage(int pin) { assert(pin == 23); return range_mv; }
struct { float state = 100; } max_temperature;
struct { bool state; void publish_state(bool x) { state = x; } } fault_high_temperature;
struct { std::string text; void publish_state(const char *x) { text = x; } } fault;
float raw_temperature = NAN;
bool fault_state_max_temperature = false, maintenance_state = false;

void sample(float x) { SAMPLE }
bool should_trip() { SHOULD_TRIP }
void message() { MESSAGE }
float report() { REPORT }

float read(float x) {
  sample(x);
  assert(fault_high_temperature.state == fault_state_max_temperature);
  if (should_trip()) {
    maintenance_state = true;
    message();
  }
  return report();
}

int main() {
  // Equal ADC counts on both sides of LibreTiny's integer mV conversion.
  float previous_legacy = INFINITY, previous = INFINITY;
  for (int count = 1; count < 2048; ++count) {
    range_mv = 3300;
    sample(count / 1000.0f);
    const float legacy = report();
    assert(std::isfinite(legacy) && legacy < previous_legacy);
    previous_legacy = legacy;
    range_mv = 2400;
    sample((count * 2400 / 2048) / 1000.0f);
    assert(std::isfinite(report()) && report() < previous);
    previous = report();
    if (count >= 200) assert(std::fabs(legacy - report()) < 0.2f);
  }
  assert(std::fabs(read(0.946f) - 20.5f) < 0.1f);
  assert(read(1.2f) < 20.0f && !maintenance_state);
  const float warm = read(0.35f);
  assert(warm > 40 && warm < 100);
  max_temperature.state = warm;
  assert(read(0.35f) == warm && !maintenance_state);
  max_temperature.state = 100;
  const float hot = read(0.12f);
  assert(hot > 100 && maintenance_state && fault_high_temperature.state);
  char expected[40];
  std::snprintf(expected, sizeof(expected), "High temperature: %.1f°C", hot);
  assert(fault.text == expected);
  read(0.10f);
  assert(fault.text == expected);  // Preserve the first trip while in maintenance.
  read(0.946f);
  assert(!fault_high_temperature.state && maintenance_state);
  for (float invalid : {0.0f, -0.1f, 2.4f, 3.3f, NAN, INFINITY}) {
    maintenance_state = false;
    assert(isnan(read(invalid)) && maintenance_state && fault_high_temperature.state);
    assert(fault.text == "Temperature sensor fault");
  }
  std::puts("PASS EARU inverse conversion, limits, fault messages and maintenance");
}
'''
    for marker, body in bodies.items():
        assert source.count(marker) == 1
        source = source.replace(marker, body)
    with tempfile.TemporaryDirectory(prefix="esphome-earu-host-") as directory:
        binary = Path(directory) / "earu-test"
        subprocess.run([os.environ.get("CXX", "clang++"), "-std=c++17",
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                        "-x", "c++", "-", "-o", str(binary)],
                       input=source, text=True, check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
