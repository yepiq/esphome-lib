// Included by thermostat_host_test.py alongside its Tuya and UART doubles.
namespace esphome {
struct Component {
  std::map<int, std::function<void()>> timers;
  virtual void setup() {}
  void set_timeout(int dp, unsigned, std::function<void()> cb) { timers[dp] = cb; }
  void cancel_timeout(int dp) { timers.erase(dp); }
};
struct Entity {
  bool known = false;
  void set_has_state(bool value) { known = value; }
  bool has_state() const { return known; }
};
namespace number {
struct Number : Entity {
  float state{};
  virtual void control(float) = 0;
  void publish_state(float value) { known = true; state = value; }
};
}
namespace datetime {
struct TimeCall {
  std::optional<uint8_t> hour, minute;
  auto get_hour() const { return hour; }
  auto get_minute() const { return minute; }
};
struct TimeEntity : Entity {
  uint8_t hour_{}, minute_{}, second_{};
  virtual void control(const TimeCall &) = 0;
  void publish_state() { known = true; }
};
}
namespace switch_ {
struct Switch : Entity {
  bool state{};
  virtual void write_state(bool) = 0;
  void publish_state(bool value) { known = true; state = value; }
};
}
}  // namespace esphome

#define ESP_LOGW(...) ((void) 0)
#include "tuya_716_settings.cpp"
#undef ESP_LOGW

void check_settings() {
  using namespace esphome;
  using namespace esphome::tuya_716_settings;
  using Bytes = std::vector<uint8_t>;
  tuya::Tuya hub;
  uart::UARTComponent wire;
  Settings settings;
  settings.set_parents(&hub, &wire);
  NightMode night(&settings);
  switch_::Switch &toggle = night;
  std::vector<SettingTime> times;
  std::vector<SettingNumber> numbers;
  times.reserve(10);
  numbers.reserve(10);
  for (int i = 0; i < 10; ++i) {
    times.emplace_back(&settings, i);
    numbers.emplace_back(&settings, i);
  }
  auto time = [&](int i) -> datetime::TimeEntity & { return times[i]; };
  auto number_at = [&](int i) -> number::Number & { return numbers[i]; };
  auto report = [&](int dp, const Bytes &data) { hub.listeners.at(dp)({tuya::TuyaDatapointType::RAW, data}); };
  auto expect = [&](int dp, const Bytes &data) {
    assert(hub.writes.size() == 1 && hub.writes[0] == std::make_pair(dp, data));
    hub.writes.clear();
  };
  settings.setup();
  time(0).control({6, 15});
  number_at(0).control(22);
  toggle.write_state(true);
  assert(hub.writes.empty() && !night.known && !times[0].known);

  Bytes schedule{6,0,0,200, 8,0,0,150, 11,30,0,150, 12,30,0,150,
                 17,0,0,220, 22,0,0,150, 8,0,0,200, 22,0,0,150};
  Bytes light{4,176,1,224,0,0,3,1};
  report(30, schedule);
  report(106, light);
  assert(hub.writes.empty() && night.state);
  assert(times[3].hour_ == 12 && times[3].minute_ == 30 && numbers[4].state == 22);
  assert(times[6].hour_ == 8 && numbers[7].state == 15);
  assert(times[8].hour_ == 20 && times[9].hour_ == 8 && numbers[8].state == 0 && numbers[9].state == 3);

  number_at(0).control(22);  // Missing limits.
  hub.listeners.at(19)({tuya::TuyaDatapointType::INTEGER, {}, 500});
  hub.listeners.at(26)({tuya::TuyaDatapointType::INTEGER, {}, 50});
  for (float val : {4.5f, 50.5f, 20.25f, NAN, 20.0f}) number_at(0).control(val);
  time(0).control({8, 0});
  time(6).control({23, 0});
  number_at(9).control(101);
  number_at(8).control(65536);
  assert(hub.writes.empty());

  number_at(0).control(27.5);
  assert(numbers[0].state == 20);
  report(30, schedule);  // Late old report must not unlock another edit.
  time(2).control({11, 45});
  schedule[2] = 1;
  schedule[3] = 19;
  expect(30, schedule);
  report(30, schedule);
  assert(numbers[0].state == 27.5);
  time(6).control({{}, 15});
  schedule[25] = 15;
  expect(30, schedule);
  report(30, schedule);
  assert(times[6].hour_ == 8 && times[6].minute_ == 15);

  time(8).control({21, 30});
  light[0] = 5;
  light[1] = 10;
  expect(106, light);
  report(106, light);
  number_at(8).control(300);
  light[4] = 1;
  light[5] = 44;
  expect(106, light);
  report(106, light);
  assert(numbers[8].state == 300);
  toggle.write_state(false);
  assert(night.state);
  light[7] = 0;
  expect(106, light);
  report(106, light);
  assert(!night.state);
  number_at(9).control(10);
  Bytes changed = light;
  changed[6] = 10;
  expect(106, changed);
  settings.timers.at(106)();
  assert(wire.tx == Bytes({0x55,0xaa,0,8,0,0,7}));
  number_at(9).control(25);
  assert(hub.writes.empty() && numbers[9].state == 3);
  report(106, changed);
  assert(numbers[9].state == 10);

  schedule.resize(24);
  report(30, schedule);
  assert(!times[6].known && !numbers[7].known);
  number_at(6).control(21);
  time(7).control({20, 0});
  assert(hub.writes.empty());
  schedule[1] = 60;
  report(30, schedule);
  number_at(1).control(20);
  for (int n = 0; n < 48; ++n) {
    report(30, Bytes(n));
    report(106, Bytes(n));
    time(0).control({5, 0});
    toggle.write_state(true);
  }
  assert(hub.writes.empty());
  std::cout << "PASS thermostat schedule, night mode, validation, feedback and readback\n";
}
