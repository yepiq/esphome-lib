#include <cassert>
#include <cmath>
#include <cstdint>
#include <functional>
#include <iostream>
#include <optional>
#include <string>
#include <vector>

#define id(value) value
#define ESP_LOGD(...) ((void) 0)
#define ESP_LOGW(...) (++warnings)

std::vector<std::string> writes;
int warnings{0};
uint32_t now{0};
uint32_t millis() { return now; }

namespace tuya {
enum class TuyaDatapointType { RAW, INTEGER, ENUM };
enum class TuyaInitState { INIT_DATAPOINT, INIT_DONE };
struct TuyaDatapoint {
  TuyaDatapointType type;
  int value_int;
  uint8_t value_enum;
};
}  // namespace tuya

struct Switch {
  std::string label;
  bool state{false};
  void turn_on() { writes.push_back(label + ":on"); state = true; }
  void turn_off() { writes.push_back(label + ":off"); state = false; }
} pb_power_dp{"pb-power"}, pb_swing_dp{"pb-swing"}, jummico_power_dp{"j-power"};

struct Number {
  float state{0};
  struct Call {
    Number *parent;
    float value{0};
    void set_value(float value) { this->value = value; }
    void perform() { writes.push_back("pb-speed:" + std::to_string(int(value))); parent->state = value; }
  };
  Call make_call() { return {this}; }
  void publish_state(float value) { state = value; }
} pb_fan_speed_dp;

struct Tuya {
  tuya::TuyaInitState init{tuya::TuyaInitState::INIT_DATAPOINT};
  std::function<void()> initialized;
  void add_on_initialized_callback(std::function<void()> callback) { initialized = callback; }
  tuya::TuyaInitState get_init_state() const { return init; }
  void force_set_integer_datapoint_value(uint8_t dp, uint32_t value) {
    assert(dp == 4);
    writes.push_back("pb-int:" + std::to_string(value));
  }
  void set_enum_datapoint_value(uint8_t dp, uint8_t value) {
    assert(dp == 4);
    writes.push_back("j-speed:" + std::to_string(value));
  }
  void force_set_enum_datapoint_value(uint8_t dp, uint8_t value) {
    assert(dp == 4 || dp == 6);
    writes.push_back((dp == 4 ? "pb-enum:" : "pb-speed:") + std::to_string(value));
  }
} jummico_tuya, pb_tuya;
int jummico_fan_speed_dp{-1};
bool jummico_syncing_fan{false};
bool pb_syncing_fan{false};
int pb_mcu_power_state{-1};
int pb_startup_speed{0};
bool pb_humidity_ready{false}, pb_apply_humidity{false};
tuya::TuyaDatapointType pb_dp4_type{};
int pb_dp4_report{-1};

struct Preference {
  inline static std::optional<int> stored;
  bool load(int *value) {
    if (!stored) return false;
    *value = *stored;
    return true;
  }
  bool save(const int *value) { stored = *value; return true; }
} pb_humidity_store;

uint32_t fnv1_hash(const char *) { return 1; }
struct Preferences {
  template<typename T> Preference make_preference(uint32_t, bool in_flash) {
    assert(in_flash);
    return {};
  }
} preferences;
auto *global_preferences = &preferences;

struct Target {
  float state{NAN};
  bool has_state() const { return !std::isnan(state); }
  void publish_state(float x) { state = x; PB_SAVE_BODY }
  std::optional<float> load() { PB_LOAD_BODY }
  void update() {
    if (auto value = load()) publish_state(*value);
  }
} pb_target_humidity;

struct Fan {
  bool state{false};
  int speed{0};
  bool oscillating{false};
  struct Call;
  std::function<void(const Call &)> control_callback;
  std::function<void(Fan *)> callback;
  struct Call {
    Fan *parent;
    std::optional<bool> state, oscillating;
    std::optional<int> speed;
    void set_state(bool value) { state = value; }
    void set_speed(int value) { speed = value; }
    void set_oscillating(bool value) { oscillating = value; }
    std::optional<bool> get_state() const { return state; }
    std::optional<int> get_speed() const { return speed; }
    void perform() {
      if (parent->control_callback) parent->control_callback(*this);
      if (state) parent->state = *state;
      if (speed) parent->speed = *speed;
      if (oscillating) parent->oscillating = *oscillating;
      parent->callback(parent);
    }
  };
  Call make_call() { return {this}; }
} pb_fan, jummico_fan;

void pb_control(const Fan::Call &x) { PB_CONTROL_BODY }
void pb_command(Fan *x) { PB_COMMAND_BODY }
void jummico_command(Fan *x) { JUMMICO_COMMAND_BODY }
void pb_power_update(bool x) { PB_DP1_BODY }
void pb_humidity_update(tuya::TuyaDatapoint x) { PB_DP4_BODY }
void pb_boot() { PB_BOOT_BODY }
void pb_ready() { PB_READY_BODY }
void pb_set_target(float x) { PB_SET_BODY }
// A new firmware boot has fresh static variables in the interval callback.
template<int Boot> void pb_tick() { PB_SYNC_BODY }
void pb_speed_update(uint8_t x) { PB_DP6_BODY }
void pb_swing_update(bool x) { PB_DP8_BODY }
void jummico_power_update(bool x) { JUMMICO_DP1_BODY }
void jummico_speed_update(uint8_t x) { JUMMICO_DP4_BODY }

void test_humidity() {
  using Type = tuya::TuyaDatapointType;
  auto report = [](int v) { pb_humidity_update({Type::INTEGER, v, 0}); };
  auto tick = pb_tick<1>;
  writes.clear();
  pb_apply_humidity = false;
  pb_boot();
  assert(!pb_target_humidity.has_state());
  pb_humidity_store.stored = 99;
  assert(!pb_target_humidity.load());
  pb_tuya.init = tuya::TuyaInitState::INIT_DONE;
  pb_tuya.initialized();
  pb_power_update(false);
  pb_ready();
  pb_humidity_update({Type::RAW, 45, 45});
  for (int v : {0, 29, 81}) report(v);
  tick();
  assert(!pb_target_humidity.has_state() && writes.empty());
  report(55);
  tick();
  assert(pb_target_humidity.state == 55 && pb_humidity_store.stored == 55);

  pb_set_target(30);
  for (int i = 0; i < 5; ++i) {
    now += 15000;
    report(50);
    pb_power_update(false);
    tick();
    assert(pb_target_humidity.state == 30 && pb_humidity_store.stored == 30 && writes.empty());
  }

  // DP1 and DP4 in either order. Ignore the startup default until the write is confirmed.
  pb_power_update(true);
  report(50);
  tick();
  assert(writes == std::vector<std::string>{"pb-int:30"});
  writes.clear();
  now += 15000;
  report(50);
  tick();
  assert(pb_target_humidity.state == 30 && writes.empty());
  report(30);
  tick();
  now += 16000;
  pb_power_update(true);
  tick();
  assert(writes.empty());
  for (int panel : {45, 50, 80}) {
    report(panel);
    tick();
    assert(pb_target_humidity.state == panel && pb_humidity_store.stored == panel && writes.empty());
  }
  report(50);
  pb_power_update(false);
  tick();
  assert(pb_target_humidity.state == 80 && writes.empty());
  report(80);
  pb_power_update(true);
  tick();
  assert(writes == std::vector<std::string>{"pb-int:80"});
  writes.clear();

  // A new command supersedes an unconfirmed one. Stopping cancels its retries.
  pb_set_target(37);
  tick();
  assert(writes == std::vector<std::string>{"pb-int:37"});
  writes.clear();
  pb_power_update(false);
  now += 20000;
  tick();
  assert(writes.empty() && pb_humidity_store.stored == 37);

  // Reboot with a running MCU. Wait for readiness and the actual DP4 encoding.
  tick = pb_tick<2>;
  pb_humidity_ready = pb_apply_humidity = false;
  pb_target_humidity.state = NAN;
  pb_boot();
  assert(pb_target_humidity.state == 37);
  pb_tuya.initialized();
  pb_power_update(true);
  tick();
  pb_ready();
  tick();
  assert(writes.empty());
  pb_humidity_update({Type::ENUM, 0, 50});
  now = UINT32_MAX - 1000;
  tick();
  assert(writes == std::vector<std::string>{"pb-enum:37"});
  for (int i = 0; i < 6; ++i) {
    now += 16000;
    pb_power_update(true);
    pb_humidity_update({Type::ENUM, 0, 50});
    tick();
  }
  assert(writes == (std::vector<std::string>{"pb-enum:37", "pb-enum:37", "pb-enum:37"}));
  assert(warnings == 1 && pb_target_humidity.state == 37 && pb_humidity_store.stored == 37);
  pb_humidity_update({Type::ENUM, 0, 40});
  tick();
  assert(pb_target_humidity.state == 40 && pb_humidity_store.stored == 40 && writes.size() == 3);

  // An MCU-only restart invalidates the last ON report. The initial DP4
  // must neither overwrite the saved target nor trigger a write before DP1.
  writes.clear();
  pb_tuya.initialized();
  report(50);
  tick();
  pb_ready();
  tick();
  pb_power_update(false);
  tick();
  assert(writes.empty() && pb_target_humidity.state == 40);
  pb_power_update(true);
  tick();
  assert(writes == std::vector<std::string>{"pb-int:40"});
  report(40);
  tick();
  pb_set_target(30);
  tick();
  for (int i = 0; i < 3; ++i) {
    now += 16000;
    tick();
  }
  report(50);  // First reply after a complete timeout is not a panel edit.
  tick();
  assert(warnings == 2 && pb_humidity_store.stored == 30 && writes.size() == 4);
  std::cout << "PASS Pro Breeze target humidity synchronization\n";
}

int main() {
  pb_fan.control_callback = pb_control;
  pb_fan.callback = pb_command;
  jummico_fan.callback = jummico_command;
  int cases = 0;
  for (bool power : {false, true}) for (bool on : {false, true})
  for (bool swing : {false, true}) for (bool oscillating : {false, true})
  for (int known : {0, 1}) for (int speed : {0, 1, 2, 3}) {
    pb_mcu_power_state = 1;
    pb_power_dp.state = power;
    pb_swing_dp.state = swing;
    pb_fan_speed_dp.state = known;
    pb_fan.state = on;
    pb_fan.oscillating = oscillating;
    pb_fan.speed = speed;
    writes.clear();
    std::vector<std::string> expected;
    if (power != on) expected.push_back(on ? "pb-power:on" : "pb-power:off");
    if (on && swing != oscillating) expected.push_back(oscillating ? "pb-swing:on" : "pb-swing:off");
    if (on && (speed == 1 || speed == 2) && known != (speed == 1 ? 1 : 0))
      expected.push_back("pb-speed:" + std::to_string(speed == 1 ? 1 : 0));
    pb_command(&pb_fan);
    assert(writes == expected);
    ++cases;
  }
  for (bool guarded : {false, true}) for (bool power : {false, true})
  for (bool on : {false, true}) for (int known : {-1, 0, 1}) for (int speed : {0, 1, 2, 3}) {
    jummico_syncing_fan = guarded;
    jummico_power_dp.state = power;
    jummico_fan_speed_dp = known;
    jummico_fan.state = on;
    jummico_fan.speed = speed;
    writes.clear();
    std::vector<std::string> expected;
    if (!guarded) {
      if (power != on) expected.push_back(on ? "j-power:on" : "j-power:off");
      if (on && (speed == 1 || speed == 2) && known != speed - 1)
        expected.push_back("j-speed:" + std::to_string(speed - 1));
    }
    jummico_command(&jummico_fan);
    assert(writes == expected);
    ++cases;
  }

  // MCU readback uses the real device callbacks, including reentrant fan commands.
  for (int known : {-1, 0, 1}) for (bool power : {false, true}) {
    jummico_syncing_fan = false;
    jummico_power_dp.state = power;
    jummico_fan_speed_dp = known;
    jummico_fan.speed = 2;
    writes.clear();
    jummico_power_update(power);
    assert(jummico_fan.state == power && !jummico_syncing_fan && writes.empty());
    assert(jummico_fan.speed == (power && known >= 0 ? known + 1 : 2));
  }
  for (uint8_t value : {0, 1, 2, 255}) {
    jummico_fan_speed_dp = -1;
    jummico_fan.speed = 2;
    writes.clear();
    jummico_speed_update(value);
    assert(!jummico_syncing_fan && writes.empty());
    assert(jummico_fan_speed_dp == (value <= 1 ? value : -1));
    assert(jummico_fan.speed == (value <= 1 ? value + 1 : 2));
  }
  // Repeated power feedback preserves speed and never commands the MCU, even
  // when the backing switch/number listeners have not received this report yet.
  for (bool cached_power : {false, true}) for (bool power : {false, true})
  for (int speed : {1, 2}) {
    pb_syncing_fan = false;
    pb_mcu_power_state = power ? 1 : 0;
    pb_power_dp.state = cached_power;
    pb_fan.speed = speed;
    writes.clear();
    pb_power_update(power);
    pb_power_update(power);
    assert(pb_fan.state == power && pb_fan.speed == speed);
    assert(!pb_syncing_fan && writes.empty());
  }
  // First report after an ESP reboot must preserve an already-running High.
  pb_mcu_power_state = -1;
  pb_fan.speed = 2;
  writes.clear();
  pb_power_update(true);
  assert(pb_fan.speed == 2 && writes.empty());

  // An appliance power cycle silently resets speed, even with stale DP6=High.
  pb_power_update(false);
  pb_fan_speed_dp.state = 0;
  pb_power_update(true);
  assert(pb_fan.state && pb_fan.speed == 1 && pb_fan_speed_dp.state == 1);
  assert(!pb_syncing_fan && writes.empty());
  pb_power_update(true);
  assert(pb_fan.speed == 1 && writes.empty());

  // A subsequent HA High command must be sent despite Tuya's stale High cache.
  pb_power_dp.state = true;
  pb_swing_dp.state = pb_fan.oscillating;
  pb_fan.speed = 2;
  pb_command(&pb_fan);
  assert(writes == std::vector<std::string>{"pb-speed:0"});
  pb_speed_update(0);
  writes.clear();
  pb_power_update(true);
  assert(pb_fan.speed == 2 && writes.empty());

  for (bool power : {false, true}) for (uint8_t value : {0, 1}) {
    pb_fan.state = power;
    pb_power_dp.state = !power;
    pb_fan_speed_dp.state = 1 - value;
    writes.clear();
    pb_speed_update(value);
    assert(pb_fan.state == power && pb_fan.speed == (value == 1 ? 1 : 2));
    assert(!pb_syncing_fan && writes.empty());
  }
  for (bool swing : {false, true}) {
    pb_fan.state = true;
    pb_power_dp.state = false;
    pb_swing_dp.state = !swing;
    writes.clear();
    pb_swing_update(swing);
    assert(pb_fan.oscillating == swing && !pb_syncing_fan && writes.empty());
  }
  // Startup intent must survive MCU Low defaults, even when previous speed was High.
  for (int requested_speed : {0, 1, 2}) {
    pb_mcu_power_state = 0;
    pb_startup_speed = 0;
    pb_fan.state = false;
    pb_fan.speed = 2;
    pb_power_dp.state = false;
    pb_fan_speed_dp.state = 0;
    pb_swing_dp.state = pb_fan.oscillating;
    writes.clear();
    auto on = pb_fan.make_call();
    on.set_state(true);
    if (requested_speed) on.set_speed(requested_speed);
    on.perform();
    assert(pb_startup_speed == requested_speed);
    assert(writes == std::vector<std::string>{"pb-power:on"});
    // A Low report may arrive before the power acknowledgment.
    pb_speed_update(1);
    pb_fan_speed_dp.state = 1;
    pb_power_update(true);
    assert(pb_fan.state && pb_fan.speed == (requested_speed ? requested_speed : 1));
    assert(pb_startup_speed == 0 && !pb_syncing_fan);
    if (requested_speed == 2) {
      assert(writes == (std::vector<std::string>{"pb-power:on", "pb-speed:0"}));
      pb_speed_update(0);
    } else {
      assert(writes == std::vector<std::string>{"pb-power:on"});
    }
    writes.clear();
    pb_power_update(true);
    assert(pb_fan.speed == (requested_speed ? requested_speed : 1) && writes.empty());
  }
  // Off cancels a startup request before the MCU acknowledges power.
  pb_mcu_power_state = 0;
  pb_startup_speed = 2;
  auto off = pb_fan.make_call();
  off.set_state(false);
  off.perform();
  assert(pb_startup_speed == 0);
  std::cout << "PASS " << cases << " fan command combinations and MCU feedback checks\n";
  test_humidity();
}
