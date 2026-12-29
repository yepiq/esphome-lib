#pragma once

#include <array>
#include <atomic>
#include <memory>
#include <vector>

#include "controls.h"
#include "esphome/components/binary_sensor/binary_sensor.h"
#include "esphome/components/camera/camera.h"
#include "esphome/components/i2c/i2c.h"
#include "esphome/components/json/json_util.h"
#include "esphome/components/number/number.h"
#include "esphome/components/switch/switch.h"
#include "esphome/core/preferences.h"
#include <esp_camera.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

namespace esphome::gc2145_camera {

class AutoSwitch;
class RegisterNumber;

class GC2145Camera final : public camera::Camera {
 public:
  void set_pins(i2c::InternalI2CBus *bus, int clock, int pwdn, std::array<int, 8> data, int vsync, int href, int pclk);
  void setup() override;
  void loop() override;
  void add_listener(camera::CameraListener *listener) override { listeners_.push_back(listener); }
  camera::CameraImageReader *create_image_reader() override;
  void request_image(camera::CameraRequester who) override { singles_.fetch_or(1U << who); }
  void start_stream(camera::CameraRequester who) override { streams_.fetch_or(1U << who); }
  void stop_stream(camera::CameraRequester who) override { streams_.fetch_and(~(1U << who)); }
#ifdef USE_GC2145_CAMERA_BENCH
  void set_settled(binary_sensor::BinarySensor *sensor) { settled_ = sensor; }
  void measure(int duration_ms, JsonObject root);
  void result(int job, int offset, JsonObject root);
  void large_still(JsonObject root);
#endif

 private:
  friend class AutoSwitch;
  friend class RegisterNumber;
  enum class Op : uint8_t { POLL, MODE, WRITE, STILL, LARGE, MEASURE };
  struct Command {
    Op op;
    int value{};
    uint8_t index{};
  };
  struct Event {
    Op op;
    Settings settings;
    bool ok;
    camera::CameraImage *image{};
    bool holding{};
  };

  bool enqueue_(Command command);
  void publish_(const Event &event);
  void worker_();
  bool configure_(framesize_t size, int mhz, pixformat_t format, const Settings &settings);
  camera::CameraImage *photo_(const Command &cmd);
  bool update_(const Command &cmd);
  bool adjust_auto_(const camera_fb_t *frame);

  i2c::InternalI2CBus *bus_{};
  camera_config_t config_{};
  ESPPreferenceObject pref_;
  AutoSwitch *switches_[3]{};
  RegisterNumber *numbers_[4]{};
  std::vector<camera::CameraListener *> listeners_;
  std::atomic<uint8_t> singles_{0}, streams_{0};
  std::weak_ptr<camera::CameraImage> last_image_;
  QueueHandle_t commands_{}, events_{};
  bool busy_{false};
  // Only the worker touches the driver and settings.
  Settings settings_;
  int64_t resume_auto_at_{};
#ifdef USE_GC2145_CAMERA_BENCH
  bool sample_(int duration_ms);
  binary_sensor::BinarySensor *settled_{};
  Settling settling_;
  bool measuring_{false}, failed_measurement_{false};
  int job_{0}, large_id_{0};
  // Readers see immutable samples up to count_, released after each capture.
  struct Sample {
    uint64_t ms;
    float mean;
  };
  static constexpr int MAX_SAMPLES = 1024;
  Sample *samples_{};
  std::atomic<int> count_{0};
#endif
};

class AutoSwitch final : public switch_::Switch {
 public:
  AutoSwitch(GC2145Camera *camera, uint8_t index) : camera_(camera), index_(index) {
    camera_->switches_[index] = this;
  }
  void write_state(bool value) override { camera_->enqueue_({GC2145Camera::Op::MODE, value, index_}); }

 private:
  GC2145Camera *camera_;
  uint8_t index_;
};

class RegisterNumber final : public number::Number {
 public:
  RegisterNumber(GC2145Camera *camera, uint8_t index) : camera_(camera), index_(index) {
    camera_->numbers_[index] = this;
  }
  void control(float value) override {
    if (std::isfinite(value) && value >= 0 && value <= 8191)
      camera_->enqueue_({GC2145Camera::Op::WRITE, int(std::round(value)), index_});
  }

 private:
  GC2145Camera *camera_;
  uint8_t index_;
};

}  // namespace esphome::gc2145_camera
