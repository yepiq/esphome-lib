#pragma once

#include <algorithm>
#include <cmath>
#include <cstring>
#include <string_view>

#include "esphome/components/tuya/tuya.h"
#include "esphome/components/uart/uart_component.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"

namespace esphome::tuya_716_uart {

// The 716 implements Tuya v3 without the heartbeat and GPIO configuration commands.
// Terminate those two requests here. The physical bus still supplies the product,
// network acknowledgement and datapoints required by the native Tuya hub.
class ThermostatUART final : public uart::UARTComponent {
 public:
  void set_uart_parent(uart::UARTComponent *bus) { this->bus_ = bus; }
  void set_tuya_parent(tuya::Tuya *hub) {
    hub->add_on_initialized_callback([this]() {
      this->initialized_ = true;
      this->retry_size_ = 0;
    });
  }

  void write_array(const uint8_t *data, size_t len) override {
    // ESPHome writes header, payload and checksum separately. Only buffer small
    // startup frames. Stream larger payloads verbatim, even if they contain 55 AA.
    while (len != 0) {
      if (this->remaining_ != 0) {
        const size_t n = std::min(len, this->remaining_);
        this->bus_->write_array(data, n);
        this->remaining_ -= n;
        data += n;
        len -= n;
        continue;
      }
      this->frame_[this->used_++] = *data++;
      --len;
      if (this->used_ < 6)
        continue;
      const size_t size = 7 + (size_t(this->frame_[4]) << 8) + this->frame_[5];
      if (size > sizeof(this->frame_)) {
        this->bus_->write_array(this->frame_, this->used_);
        this->remaining_ = size - this->used_;
      } else if (this->used_ == size) {
        this->send_frame_();
      } else {
        continue;
      }
      this->used_ = 0;
    }
  }

  size_t available() override {
    if (this->reply_size_)
      return this->reply_size_;
    if (!this->ready_)
      this->collect_();
    return this->ready_;
  }
  bool peek_byte(uint8_t *data) override {
    if (!this->available())
      return false;
    *data = this->reply_size_ ? *this->reply_ : this->rx_[0];
    return true;
  }
  bool read_array(uint8_t *data, size_t len) override {
    if (len > this->available())
      return false;
    if (!this->reply_size_) {
      std::memcpy(data, this->rx_, len);
      this->ready_ -= len;
      this->buffered_ -= len;
      std::memmove(this->rx_, this->rx_ + len, this->buffered_);
      return true;
    }
    std::memcpy(data, this->reply_, len);
    this->reply_ += len;
    this->reply_size_ -= len;
    return true;
  }
  uart::UARTFlushResult flush() override { return this->bus_->flush(); }

  void update_weather(float temperature, std::string_view unit, float humidity, std::string_view condition) {
    if (!this->initialized_ || !std::isfinite(temperature) || !std::isfinite(humidity) || humidity < 0 ||
        humidity > 100 || condition.empty() || condition == "unknown" || condition == "unavailable")
      return;
    if (unit == "°F")
      temperature = (temperature - 32) / 1.8f;
    else if (unit != "°C")
      return;
    if (temperature < -100 || temperature > 100)
      return;

    // Stock 716 command 0x34 uses field/length/value tuples. Temperature is signed, whole Celsius.
    const uint16_t degrees = static_cast<int16_t>(std::lround(temperature));
    const uint8_t percent = std::lround(humidity);
    const uint8_t icon = weather_icon_(condition);
    uint8_t frame[] = {0x55, 0xAA, 0, 0x34, 0, 10, 1, 2, uint8_t(degrees >> 8), uint8_t(degrees),
                       2, 1, percent, 3, 1, icon, 0};
    if (!this->weather_requested_ && std::memcmp(this->last_weather_, frame + 6, 10) == 0)
      return;
    for (size_t i = 0; i < sizeof(frame) - 1; ++i)
      frame[16] += frame[i];
    this->bus_->write_array(frame, sizeof(frame));
    std::memcpy(this->last_weather_, frame + 6, 10);
    this->weather_requested_ = false;
    ESP_LOGD("tuya_716.weather", "Sent %d °C, %u%%, icon %u", int(int16_t(degrees)), percent, icon);
  }

 protected:
  void check_logger_conflict() override {}

  static uint8_t weather_icon_(std::string_view condition) {
    if (condition == "sunny" || condition == "clear-night")
      return 1;
    if (condition == "cloudy" || condition == "partlycloudy")
      return 2;
    if (condition == "rainy" || condition == "pouring" || condition == "lightning-rainy")
      return 3;
    if (condition == "snowy")
      return 4;
    if (condition == "snowy-rainy" || condition == "hail")
      return 5;
    return 0;
  }

  // Only the empty R9Lite weather poll conflicts with ESPHome's extended services.
  // Match at frame boundaries, including split reads and multiple frames in a burst.
  void collect_() {
    static constexpr uint8_t request[] = {0x55, 0xAA, 3, 0x34, 0, 0, 0x36};
    const size_t count = std::min(sizeof(this->rx_) - this->buffered_, this->bus_->available());
    if (this->buffered_ && millis() - this->last_rx_ >= 300) {
      this->ready_ = this->buffered_;  // Let the native parser handle a truncated frame.
      return;
    }
    if (!count || !this->bus_->read_array(this->rx_ + this->buffered_, count))
      return;
    this->last_rx_ = millis();
    this->buffered_ += count;
    while (this->buffered_ - this->ready_ >= sizeof(request)) {
      auto *head = this->rx_ + this->ready_;
      const size_t size = 7 + (size_t(head[4]) << 8) + head[5];
      if (head[0] != 0x55 || head[1] != 0xAA || size > sizeof(this->rx_)) {
        ++this->ready_;
      } else if (size > this->buffered_ - this->ready_) {
        break;
      } else if (std::memcmp(head, request, sizeof(request)) == 0) {
        this->weather_requested_ = true;
        this->buffered_ -= sizeof(request);
        std::memmove(head, head + sizeof(request), this->buffered_ - this->ready_);
        ESP_LOGD("tuya_716.weather", "MCU requested weather");
      } else {
        this->ready_ += size;
      }
    }
  }

  void send_frame_() {
    static constexpr uint8_t heartbeat[] = {0x55, 0xAA, 0x03, 0x00, 0x00, 0x01, 0x01, 0x04};
    static constexpr uint8_t no_gpio[] = {0x55, 0xAA, 0x03, 0x02, 0x00, 0x00, 0x04};
    const uint8_t command = this->frame_[3];
    if (this->used_ == 7 && command == 0x00) {
      this->reply_ = heartbeat;
      this->reply_size_ = sizeof(heartbeat);
      // A missed reply can strand native startup after its short retry window.
      // Retry only discovery on the next heartbeat, never a control write.
      if (this->retry_size_)
        this->bus_->write_array(this->retry_, this->retry_size_);
      return;
    }
    if (this->used_ == 7 && command == 0x02) {
      this->reply_ = no_gpio;
      this->reply_size_ = sizeof(no_gpio);
      this->retry_size_ = 0;  // Product received. Wait for the API client.
      return;
    }
    // The MCU acknowledges 0x08 but withholds reports while offline. Let the
    // hub wait for the connected status (0x04) before it starts that query.
    if (!this->initialized_) {
      const bool wifi = command == 0x03 && this->used_ == 8;
      if (wifi && this->frame_[6] != 0x04) {
        this->retry_size_ = 0;
        return;
      }
      if (wifi || (this->used_ == 7 && (command == 0x01 || command == 0x08))) {
        std::memcpy(this->retry_, this->frame_, this->used_);
        this->retry_size_ = this->used_;
      }
    }
    this->bus_->write_array(this->frame_, this->used_);
  }

  uart::UARTComponent *bus_{nullptr};
  uint8_t rx_[255]{};  // Native Tuya frame limit
  size_t buffered_{0};
  size_t ready_{0};
  uint32_t last_rx_{0};
  bool weather_requested_{true};
  uint8_t last_weather_[10]{};
  const uint8_t *reply_{nullptr};
  size_t reply_size_{0};
  size_t remaining_{0};
  uint8_t frame_[8]{};
  uint8_t retry_[8]{};
  uint8_t used_{0};
  uint8_t retry_size_{0};
  bool initialized_{false};
};

}  // namespace esphome::tuya_716_uart
