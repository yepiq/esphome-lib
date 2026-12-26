#pragma once

#include <algorithm>
#include <cstring>

#include "esphome/components/tuya/tuya.h"
#include "esphome/components/uart/uart_component.h"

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

  size_t available() override { return this->reply_size_ ? this->reply_size_ : this->bus_->available(); }
  bool peek_byte(uint8_t *data) override {
    if (!this->reply_size_)
      return this->bus_->peek_byte(data);
    *data = *this->reply_;
    return true;
  }
  bool read_array(uint8_t *data, size_t len) override {
    if (!this->reply_size_)
      return this->bus_->read_array(data, len);
    if (len > this->reply_size_)
      return false;
    std::memcpy(data, this->reply_, len);
    this->reply_ += len;
    this->reply_size_ -= len;
    return true;
  }
  uart::UARTFlushResult flush() override { return this->bus_->flush(); }

 protected:
  void check_logger_conflict() override {}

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
