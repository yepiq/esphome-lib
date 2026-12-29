#pragma once

#include "esphome/components/ble_keyboard/ble_keyboard.h"
#include "esphome/components/button/button.h"
#include "esphome/components/number/number.h"
#include "esphome/components/sensor/sensor.h"
#include "esphome/core/helpers.h"

namespace esphome::ble_keyboard_remote {

class Remote;

class RemoteKey : public button::Button {
  friend class Remote;

 protected:
  void press_action() override;
  Remote *parent_{nullptr};
  const char *name_{nullptr};
  std::string action_;
};

// The keyboard is the sole Bluedroid server. All commands run on ESPHome's main loop.
class Remote : public Component {
 public:
  Remote(ble_keyboard::BleKeyboard *keyboard, number::Number *window) : keyboard_(keyboard), window_(window) {}
  void add_key(RemoteKey *key, const char *name, const char *action);
#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
  void set_counters(sensor::Sensor *sent, sensor::Sensor *missed) {
    sent_ = sent;
    missed_ = missed;
  }
  void setup() override { reset_counts(); }
  void reset_counts();
  void burst(const std::string &key, int count, int interval_ms);
#endif
  void loop() override;
  void pair();
  void connect();
  void unpair();
  void send_channel(const std::string &channel, int gap_ms, bool ok);
  void cancel();

 protected:
  friend class RemoteKey;
  bool connected_() const { return keyboard_->is_connected() && keyboard_->is_paired(); }
  void send_(const std::string &action);
  void advertise_(bool pairing, uint32_t duration_ms);
  void stop_advertising_();
  RemoteKey *find_key_(const std::string &name);
  void start_(int count, int spacing_ms, bool burst);

  ble_keyboard::BleKeyboard *keyboard_;
  number::Number *window_;
#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
  sensor::Sensor *sent_{nullptr};
  sensor::Sensor *missed_{nullptr};
  uint32_t sent_count_{0};
  uint32_t missed_count_{0};
#endif
  uint32_t window_start_{0};
  uint32_t window_ms_{0};

  std::vector<RemoteKey *> keys_;
  // A channel needs six digits and OK. A burst repeats just the first slot.
  RemoteKey *sequence_[7]{};
  uint32_t remaining_{0};
  uint8_t index_{0};
  bool burst_{false};
  uint32_t spacing_ms_{0};
  uint32_t next_ms_{0};
  HighFrequencyLoopRequester fast_loop_;
};

}  // namespace esphome::ble_keyboard_remote
