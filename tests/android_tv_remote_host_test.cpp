#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

using esp_err_t = int;
using esp_gatt_if_t = int;
enum { ESP_OK, BLE_ADDR_TYPE_RANDOM, ADV_CHNL_ALL, ADV_TYPE_IND, ADV_TYPE_DIRECT_IND_LOW, ESP_LE_KEY_PID = 8 };
struct esp_ble_adv_params_t {
  int adv_int_min, adv_int_max, own_addr_type, channel_map, adv_type, peer_addr_type;
  uint8_t peer_addr[6];
};
struct esp_ble_bond_dev_t {
  uint8_t bd_addr[6]{1};
  struct {
    int key_mask{ESP_LE_KEY_PID};
    struct {
      int addr_type{0};
      uint8_t static_addr[6]{2};
    } pid_key;
  } bond_key;
};
static esp_ble_bond_dev_t bond;
static esp_err_t esp_ble_get_bond_device_list(int *, esp_ble_bond_dev_t *out) {
  *out = bond;
  return ESP_OK;
}

static uint32_t clock_ms;
static int starts, stops, warnings;
static bool fail_stop, fail_down, fail_release, duplicate;
static esp_ble_adv_params_t last_adv;
static std::vector<std::string> keys;
static std::vector<uint32_t> times;
#define ESP_LOGW(...) (++warnings)
#define ESP_LOGI(...) ((void) 0)

namespace esphome {
uint32_t millis() { return clock_ms; }
struct Component { virtual void setup() {} virtual void loop() {} };
struct HighFrequencyLoopRequester { void start() {} void stop() {} };
namespace button {
struct Button { virtual void press_action() = 0; void press() { press_action(); } };
}
namespace sensor {
struct Sensor { float state; void publish_state(float n) { state = n; } };
}
namespace number {
struct Number { float state = 8; };
}
namespace ble_keyboard {
struct BleKeyboard {
  struct Host { bool occupied{}; int addr_type{1}; uint8_t addr[6]{1}; } host;
  bool connected{};
  const Host &get_host_slot(int slot) { assert(slot == 0); return host; }
  bool is_connected() { return connected; }
  bool is_paired() { return connected && host.occupied; }
  void forget_all_hosts() { host.occupied = connected = false; }
  void execute_action(const std::string &key);
};
}
}  // namespace esphome

#include "ble_keyboard_remote.cpp"

extern "C" esp_err_t __real_esp_ble_gap_start_advertising(esp_ble_adv_params_t *params) {
  ++starts;
  last_adv = *params;
  return ESP_OK;
}
extern "C" esp_err_t __real_esp_ble_gap_stop_advertising() {
  ++stops;
  return fail_stop ? -1 : ESP_OK;
}
extern "C" esp_err_t __real_esp_ble_gatts_send_indicate(int, uint16_t, uint16_t, uint16_t, uint8_t *data, bool) {
  return (data[1] ? fail_down : fail_release) ? -1 : ESP_OK;
}
void esphome::ble_keyboard::BleKeyboard::execute_action(const std::string &key) {
  assert(connected);
  keys.push_back(key);
  times.push_back(clock_ms);
  if (duplicate)
    return;
  uint8_t report[]{0, 1};
#ifndef USE_BLE_KEYBOARD_REMOTE_BENCH
  auto __wrap_esp_ble_gatts_send_indicate = __real_esp_ble_gatts_send_indicate;
#endif
  __wrap_esp_ble_gatts_send_indicate(0, 0, 0, 2, report, false);
  clock_ms += key == "ok" || key == "power" ? 50 : 30;
  report[1] = 0;
  __wrap_esp_ble_gatts_send_indicate(0, 0, 0, 2, report, false);
}

int main() {
  using namespace esphome;
  ble_keyboard::BleKeyboard keyboard;
  number::Number window;
  sensor::Sensor sent, missed;
  ble_keyboard_remote::Remote remote(&keyboard, &window);
#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
  remote.set_counters(&sent, &missed);
#endif
  ble_keyboard_remote::RemoteKey zero, seven, ok, power, up;
  remote.add_key(&zero, "Digit 0", "0");
  remote.add_key(&seven, "Digit 7", "7");
  remote.add_key(&ok, "OK", "ok");
  remote.add_key(&power, "Power", "power");
  remote.add_key(&up, "Channel Up", "up");
  auto tick = [&](uint32_t ms) { clock_ms += ms; remote.loop(); };
  auto automatic = [] {
    __wrap_esp_ble_gap_stop_advertising();
    __wrap_esp_ble_gap_start_advertising(nullptr);
  };

  remote.setup();
#ifndef USE_BLE_KEYBOARD_REMOTE_BENCH
  keyboard.host.occupied = keyboard.connected = true;
  remote.send_channel("07", 150, true);
  tick(0);
  tick(150);
  tick(150);
  assert((keys == std::vector<std::string>{"0", "7", "ok"}));
  keyboard.connected = false;
  ok.press();
  assert(keys.size() == 3);
  puts("PASS Android TV general remote without bench counters");
#else
  automatic();
  power.press();
  remote.connect();
  assert(!starts && !stops && !missed.state);
  remote.pair();
  assert(starts == 1 && last_adv.adv_type == ADV_TYPE_IND);
  tick(119999);
  assert(!stops);
  tick(1);
  assert(stops == 1);
  remote.pair();
  keyboard.host.occupied = keyboard.connected = true;
  tick(1);  // Connecting automatically stops BLE advertising.
  keyboard.connected = false;
  automatic();
  tick(120000);
  assert(starts == 2 && stops == 1);

  remote.setup();
  automatic();
  assert(starts == 2);
  clock_ms = UINT32_MAX - 1000;
  power.press();
  assert(last_adv.adv_type == ADV_TYPE_DIRECT_IND_LOW && last_adv.peer_addr[0] == 2);
  automatic();  // Ignore HomeOps' directed-to-open fallback.
  tick(7999);
  assert(starts == 3 && stops == 1);
  fail_stop = true;
  tick(1);
  fail_stop = false;
  tick(1);
  assert(stops == 3);
  bond.bond_key.key_mask = 0;
  window.state = 12;
  remote.connect();
  assert(last_adv.peer_addr[0] == 1);
  tick(11999);
  assert(stops == 3);
  tick(1);
  assert(stops == 4);
  power.press();
  keyboard.connected = true;
  tick(100);
  remote.connect();
  remote.pair();
  tick(12000);
  assert(starts == 5 && keys.empty() && !sent.state && !missed.state);
  power.press();
  assert(keys.back() == "power" && sent.state == 1);

  fail_down = true;
  ok.press();
  fail_down = false;
  duplicate = true;
  ok.press();
  duplicate = false;
  assert(sent.state == 1 && missed.state == 2);
  fail_release = true;
  int before = warnings;
  ok.press();
  fail_release = false;
  assert(warnings == before + 1 && sent.state == 2 && missed.state == 2);
  remote.reset_counts();
  assert(!sent.state && !missed.state);

  keys.clear();
  times.clear();
  clock_ms = 0;
  remote.burst("Unpair TV", 1, 200);
  remote.burst("0", 10001, 200);
  remote.burst("7", 1, 0);
  remote.send_channel("7x", 1, true);
  remote.send_channel("7777777", 1, true);
  remote.send_channel("7", -1, true);
  tick(1);
  assert(keys.empty());
  remote.send_channel("007", 150, true);
  remote.burst("7", 1, 200);
  tick(0);
  tick(149);
  assert(sent.state == 1);
  tick(1);
  tick(150);
  tick(150);
  assert((keys == std::vector<std::string>{"0", "0", "7", "ok"}));
  assert((times == std::vector<uint32_t>{1, 181, 361, 541}));
  remote.send_channel("77", 0, false);
  tick(0);
  tick(0);
  tick(500);
  assert(keys.size() == 6 && keys.back() == "7" && sent.state == 6);

  times.clear();
  clock_ms = UINT32_MAX - 99;
  remote.burst("CHANNEL_up", 3, 200);
  remote.send_channel("7", 1, true);
  tick(0);
  tick(169);
  assert(times.size() == 1);
  tick(1);
  tick(170);
  assert(times.size() == 3 && times[1] == 100 && times[2] == 300 && keys.back() == "up");
  remote.burst("7", 3, 100);
  tick(0);
  keyboard.connected = false;
  tick(1);
  automatic();
  ok.press();
  remote.burst("7", 1, 100);
  keyboard.connected = true;
  tick(1000);
  assert(sent.state == 10 && missed.state == 1 && keys.size() == 10);
  remote.unpair();
  automatic();
  remote.connect();
  assert(!keyboard.connected && !keyboard.host.occupied && starts == 5);
  puts("PASS Android TV advertising windows, HID counters and local sequences");
#endif
}
