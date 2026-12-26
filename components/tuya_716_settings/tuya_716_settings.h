#pragma once

#include <vector>
#include "esphome/components/datetime/time_entity.h"
#include "esphome/components/number/number.h"
#include "esphome/components/switch/switch.h"
#include "esphome/components/tuya/tuya.h"
#include "esphome/components/uart/uart_component.h"

namespace esphome::tuya_716_settings {

class SettingTime;
class SettingNumber;
class NightMode;

class Settings final : public Component {
 public:
  void set_parents(tuya::Tuya *hub, uart::UARTComponent *bus) {
    this->hub_ = hub;
    this->bus_ = bus;
  }
  void setup() override;

 protected:
  friend class SettingTime;
  friend class SettingNumber;
  friend class NightMode;
  using Bytes = std::vector<uint8_t>;
  struct Block {
    uint8_t dp;
    Bytes reported{};
    Bytes pending{};
  };

  void receive_(Block &block, const tuya::TuyaDatapoint &dp);
  void submit_(Block &block, Bytes value);
  void set_time_(uint8_t index, uint8_t hour, uint8_t minute);
  void set_number_(uint8_t index, float value);
  void set_night_mode_(bool enabled);
  bool writable_(const Block &block);

  tuya::Tuya *hub_{nullptr};
  uart::UARTComponent *bus_{nullptr};
  Block schedule_{30};
  Block backlight_{106};
  int lower_{-1};
  int upper_{-1};
  // Six workday events, two weekend events, then two backlight fields per type.
  SettingTime *times_[10]{};
  SettingNumber *numbers_[10]{};
  NightMode *night_mode_{nullptr};
};

class SettingTime final : public datetime::TimeEntity {
 public:
  SettingTime(Settings *parent, uint8_t index) : parent_(parent), index_(index) {
    parent->times_[index] = this;
  }
  void report(uint16_t minutes);

 protected:
  void control(const datetime::TimeCall &call) override;
  Settings *parent_;
  uint8_t index_;
};

class SettingNumber final : public number::Number {
 public:
  SettingNumber(Settings *parent, uint8_t index) : parent_(parent), index_(index) {
    parent->numbers_[index] = this;
  }
  void report(float value) {
    if (!this->has_state() || this->state != value)
      this->publish_state(value);
  }

 protected:
  void control(float value) override { this->parent_->set_number_(this->index_, value); }
  Settings *parent_;
  uint8_t index_;
};

class NightMode final : public switch_::Switch {
 public:
  explicit NightMode(Settings *parent) : parent_(parent) { parent->night_mode_ = this; }

 protected:
  void write_state(bool state) override { this->parent_->set_night_mode_(state); }
  Settings *parent_;
};

}  // namespace esphome::tuya_716_settings
