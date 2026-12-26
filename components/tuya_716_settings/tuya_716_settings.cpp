#include "tuya_716_settings.h"

#include <cmath>
#include <utility>
#include "esphome/core/log.h"

namespace esphome::tuya_716_settings {

static const char *const TAG = "tuya_716.settings";
static constexpr uint8_t EVENTS = 8;
static constexpr uint8_t WORKDAY_EVENTS = 6;

static uint16_t get_word(const uint8_t *p) { return (uint16_t(p[0]) << 8) | p[1]; }
static void put_word(uint8_t *p, uint16_t value) {
  p[0] = value >> 8;
  p[1] = value & 0xFF;
}

static uint16_t event_minutes(const uint8_t *p) { return p[0] * 60 + p[1]; }

static bool valid_schedule(const std::vector<uint8_t> &data) {
  if (data.size() != WORKDAY_EVENTS * 4 && data.size() != EVENTS * 4)
    return false;
  for (size_t offset = 0; offset < data.size(); offset += 4) {
    const auto *event = data.data() + offset;
    if (event[0] > 23 || event[1] > 59 || get_word(event + 2) < 50 || get_word(event + 2) > 950)
      return false;
    if (offset != 0 && offset != WORKDAY_EVENTS * 4 && event_minutes(event) <= event_minutes(event - 4))
      return false;
  }
  return true;
}

static bool valid_backlight(const std::vector<uint8_t> &data) {
  return data.size() == 8 && get_word(data.data()) < 1440 && get_word(data.data() + 2) < 1440 &&
         data[6] >= 1 && data[6] <= 100 && data[7] <= 1;
}

void Settings::setup() {
  using namespace tuya;
  this->hub_->register_listener(30, [this](const TuyaDatapoint &dp) { this->receive_(this->schedule_, dp); });
  this->hub_->register_listener(106, [this](const TuyaDatapoint &dp) { this->receive_(this->backlight_, dp); });
  // Use confirmed limits in tenths of a degree, independent of optimistic number updates.
  this->hub_->register_listener(19, [this](const TuyaDatapoint &dp) {
    this->upper_ = dp.type == TuyaDatapointType::INTEGER ? dp.value_int : -1;
  });
  this->hub_->register_listener(26, [this](const TuyaDatapoint &dp) {
    this->lower_ = dp.type == TuyaDatapointType::INTEGER ? dp.value_int : -1;
  });
}

void Settings::receive_(Block &block, const tuya::TuyaDatapoint &dp) {
  const auto &data = dp.value_raw;
  const bool schedule = &block == &this->schedule_;
  if (dp.type != tuya::TuyaDatapointType::RAW || !(schedule ? valid_schedule(data) : valid_backlight(data))) {
    ESP_LOGW(TAG, "Ignoring invalid DP%u (%u bytes)", block.dp, unsigned(data.size()));
    block.reported.clear();
    return;
  }
  if (block.pending == data) {
    this->cancel_timeout(block.dp);
    block.pending.clear();
  }
  block.reported = data;
  if (schedule) {
    for (size_t i = 0; i < EVENTS; ++i) {
      if (i * 4 >= data.size()) {
        this->times_[i]->set_has_state(false);
        this->numbers_[i]->set_has_state(false);
        continue;
      }
      const auto *event = data.data() + i * 4;
      this->times_[i]->report(event_minutes(event));
      this->numbers_[i]->report(get_word(event + 2) / 10.0f);
    }
  } else {
    this->times_[EVENTS]->report(get_word(data.data()));
    this->times_[EVENTS + 1]->report(get_word(data.data() + 2));
    this->numbers_[EVENTS]->report(get_word(data.data() + 4));
    this->numbers_[EVENTS + 1]->report(data[6]);
    this->night_mode_->publish_state(data[7] != 0);
  }
}

bool Settings::writable_(const Block &block) {
  if (block.reported.empty() || !block.pending.empty()) {
    ESP_LOGW(TAG, "Waiting for MCU feedback on DP%u", block.dp);
    return false;
  }
  return true;
}

void Settings::submit_(Block &block, Bytes value) {
  if (value == block.reported)
    return;
  block.pending = std::move(value);
  this->set_timeout(block.dp, 5000, [this, &block]() {
    // A lost confirmation leaves the current value uncertain. Request a fresh
    // snapshot before accepting another edit, never replay a settings write.
    ESP_LOGW(TAG, "No confirmation for DP%u, requesting settings", block.dp);
    block.pending.clear();
    block.reported.clear();
    static constexpr uint8_t query[] = {0x55, 0xAA, 0, 8, 0, 0, 7};
    this->bus_->write_array(query, sizeof(query));
  });
  this->hub_->set_raw_datapoint_value(block.dp, block.pending);
}

void Settings::set_time_(uint8_t index, uint8_t hour, uint8_t minute) {
  auto &block = index < EVENTS ? this->schedule_ : this->backlight_;
  if (!this->writable_(block) || hour > 23 || minute > 59)
    return;
  auto data = block.reported;
  if (index < EVENTS) {
    if (index * 4U >= data.size())
      return;
    data[index * 4] = hour;
    data[index * 4 + 1] = minute;
    if (!valid_schedule(data)) {
      ESP_LOGW(TAG, "Schedule times must stay in chronological order within each day group");
      return;
    }
  } else {
    put_word(data.data() + (index - EVENTS) * 2, hour * 60 + minute);
  }
  this->submit_(block, std::move(data));
}

void Settings::set_number_(uint8_t index, float value) {
  auto &block = index < EVENTS ? this->schedule_ : this->backlight_;
  if (!this->writable_(block) || !std::isfinite(value))
    return;
  auto data = block.reported;
  if (index < EVENTS) {
    if (index * 4U >= data.size() || value < 5 || value > 95 || std::floor(value * 2) != value * 2)
      return;
    const int tenths = std::lround(value * 10);
    if (this->lower_ < 0 || tenths < this->lower_ || tenths > this->upper_) {
      ESP_LOGW(TAG, "Schedule temperature outside confirmed MCU limits");
      return;
    }
    put_word(data.data() + index * 4 + 2, tenths);
  } else if (index == EVENTS) {
    if (value < 0 || value > 65535 || std::floor(value) != value)
      return;
    put_word(data.data() + 4, uint16_t(value));
  } else {
    if (value < 1 || value > 100 || std::floor(value) != value)
      return;
    data[6] = uint8_t(value);
  }
  this->submit_(block, std::move(data));
}

void Settings::set_night_mode_(bool enabled) {
  if (!this->writable_(this->backlight_))
    return;
  auto data = this->backlight_.reported;
  data[7] = enabled;
  this->submit_(this->backlight_, std::move(data));
}

void SettingTime::report(uint16_t minutes) {
  if (this->has_state() && this->hour_ == minutes / 60 && this->minute_ == minutes % 60)
    return;
  this->hour_ = minutes / 60;
  this->minute_ = minutes % 60;
  this->second_ = 0;
  this->publish_state();
}

void SettingTime::control(const datetime::TimeCall &call) {
  if (!this->has_state())
    return;
  this->parent_->set_time_(this->index_, call.get_hour().value_or(this->hour_), call.get_minute().value_or(this->minute_));
}

}  // namespace esphome::tuya_716_settings
