#include "gc2145_camera.h"

#include <driver/gpio.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <img_converters.h>
#include "esphome/core/log.h"

namespace esphome::gc2145_camera {
static constexpr const char *TAG = "gc2145_camera";
static constexpr uint32_t PREF_KEY = 0x2145ca02;
static constexpr uint8_t API_MASK = 1U << camera::API_REQUESTER;
static constexpr size_t JPEG_LIMIT = 512 * 1024;

static uint64_t frame_time(const camera_fb_t *frame) {
  return uint64_t(frame->timestamp.tv_sec) * 1000000 + frame->timestamp.tv_usec;
}

class Image final : public camera::CameraImage {
 public:
  explicit Image(uint8_t mask) : mask_(mask) {}
  ~Image() override { heap_caps_free(data_); }
  size_t get_data_length() override { return size_; }
  uint8_t *get_data_buffer() override { return data_; }
  bool was_requested_by(camera::CameraRequester who) const override { return mask_ & (1U << who); }

  bool encode(camera_fb_t *frame, int quality, int job) {
    // frame2jpg() has a fixed 128 KiB sink that silently truncates large images.
    // Use the callback encoder and reject overflow even if it reports success.
    capacity_ = std::min(JPEG_LIMIT, heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM));
    if (capacity_ < 16384)
      return false;
    data_ = static_cast<uint8_t *>(heap_caps_malloc(capacity_, MALLOC_CAP_SPIRAM));
    if (!data_)
      return false;

    data_[0] = 0xff;
    data_[1] = 0xd8;
    size_ = 2;
#ifdef USE_GC2145_CAMERA_BENCH
    // A JPEG COM segment travels with exactly this image, even on a stream.
    char tag[80];
    const int n = snprintf(tag, sizeof(tag), "capture_ms=%llu job=%d", frame_time(frame) / 1000ULL, job);
    data_[2] = 0xff;
    data_[3] = 0xfe;
    data_[4] = 0;
    data_[5] = n + 2;
    memcpy(data_ + 6, tag, n);
    size_ = 6 + n;
#endif
    const size_t prefix = size_;
    if (!frame2jpg_cb(frame, quality, append_, this) || overflow_ || size_ < prefix + 2)
      return false;
    return data_[size_ - 2] == 0xff && data_[size_ - 1] == 0xd9;
  }

 private:
  static size_t append_(void *ctx, size_t index, const void *buf, size_t len) {
    auto *self = static_cast<Image *>(ctx);
    if (!len)
      return 0;
    // Both encoders already supplied the SOI before any optional comment.
    const size_t skip = index < 2 ? std::min(2 - index, len) : 0;
    if (len - skip > self->capacity_ - self->size_) {
      self->overflow_ = true;
      return 0;
    }
    memcpy(self->data_ + self->size_, static_cast<const uint8_t *>(buf) + skip, len - skip);
    self->size_ += len - skip;
    return len;
  }
  uint8_t mask_;
  uint8_t *data_{};
  size_t size_{}, capacity_{};
  bool overflow_{};
};

class Reader final : public camera::CameraImageReader {
 public:
  ~Reader() override { high_frequency_.stop(); }
  void set_image(std::shared_ptr<camera::CameraImage> image) override {
    image_ = std::move(image);
    offset_ = 0;
    // Let the API refill the TCP send buffer as soon as the peer drains it.
    high_frequency_.start();
  }
  size_t available() const override { return image_ ? image_->get_data_length() - offset_ : 0; }
  uint8_t *peek_data_buffer() override { return image_->get_data_buffer() + offset_; }
  void consume_data(size_t count) override { offset_ += count; }
  void return_image() override {
    high_frequency_.stop();
    image_.reset();
  }

 private:
  std::shared_ptr<camera::CameraImage> image_;
  size_t offset_{};
  HighFrequencyLoopRequester high_frequency_;
};

camera::CameraImageReader *GC2145Camera::create_image_reader() { return new Reader; }

void GC2145Camera::set_pins(i2c::InternalI2CBus *bus, int clock, int pwdn, std::array<int, 8> data,
                            int vsync, int href, int pclk) {
  bus_ = bus;
  config_.pin_pwdn = pwdn;
  config_.pin_xclk = clock;
  config_.pin_reset = config_.pin_sccb_sda = config_.pin_sccb_scl = -1;
  config_.pin_vsync = vsync;
  config_.pin_href = href;
  config_.pin_pclk = pclk;
  config_.pin_d0 = data[0];
  config_.pin_d1 = data[1];
  config_.pin_d2 = data[2];
  config_.pin_d3 = data[3];
  config_.pin_d4 = data[4];
  config_.pin_d5 = data[5];
  config_.pin_d6 = data[6];
  config_.pin_d7 = data[7];
  config_.fb_location = CAMERA_FB_IN_PSRAM;
}

void GC2145Camera::setup() {
  config_.sccb_i2c_port = bus_->get_port();
  pref_ = global_preferences->make_preference<Settings>(PREF_KEY);
  if (!pref_.load(&settings_)) {
    auto legacy = global_preferences->make_preference<SettingsV1>(0x2145ca01);
    legacy.load(static_cast<SettingsV1 *>(&settings_));
  }
#ifdef USE_GC2145_CAMERA_BENCH
  settled_->publish_initial_state(false);
  samples_ = static_cast<Sample *>(heap_caps_calloc(MAX_SAMPLES, sizeof(Sample), MALLOC_CAP_SPIRAM));
  if (!samples_) {
    mark_failed(LOG_STR("Cannot allocate brightness samples"));
    return;
  }
#endif
  commands_ = xQueueCreate(12, sizeof(Command));
  events_ = xQueueCreate(12, sizeof(Event));
  if (!commands_ || !events_ ||
      xTaskCreatePinnedToCore([](void *p) { static_cast<GC2145Camera *>(p)->worker_(); },
                             "gc2145", 8192, this, 2, nullptr, 1) != pdPASS)
    mark_failed(LOG_STR("Cannot allocate camera worker"));
}

bool GC2145Camera::enqueue_(Command cmd) {
  if (!is_failed() && xQueueSend(commands_, &cmd, 0) == pdTRUE)
    return true;
  ESP_LOGW(TAG, "Camera queue unavailable");
  return false;
}

#ifdef USE_GC2145_CAMERA_BENCH
void GC2145Camera::measure(int duration_ms, JsonObject root) {
  if (duration_ms < 1 || duration_ms > 30000) {
    root["error"] = "duration_ms must be 1..30000";
    return;
  }
  if (!busy_)
    count_.store(0);
  if (busy_ || !enqueue_({Op::MEASURE, duration_ms})) {
    root["error"] = "busy";
    return;
  }
  measuring_ = busy_ = true;
  settling_.reset();
  settled_->publish_state(false);
  failed_measurement_ = false;
  root["job"] = ++job_;
}

void GC2145Camera::result(int job, int offset, JsonObject root) {
  if (!job_ || job != job_ || offset < 0) {
    root["error"] = "unknown job or offset";
    return;
  }
  root["job"] = job_;
  root["done"] = !measuring_;
  root["settled"] = settled_->state;
  if (failed_measurement_)
    root["error"] = "incomplete measurement";
  const int count = count_.load();
  root["count"] = count;
  auto rows = root["samples"].to<JsonArray>();
  for (int i = offset; i < count && i - offset < 32; ++i) {
    auto row = rows.add<JsonArray>();
    row.add(samples_[i].ms);
    row.add(samples_[i].mean);
  }
}

void GC2145Camera::large_still(JsonObject root) {
  if (busy_ || !last_image_.expired() || !enqueue_({Op::LARGE, large_id_ + 1})) {
    root["error"] = "busy";
    return;
  }
  busy_ = true;
  settling_.reset();
  settled_->publish_state(false);
  root["job"] = ++large_id_;
}
#endif

void GC2145Camera::publish_(const Event &ev) {
#ifdef USE_GC2145_CAMERA_BENCH
  if (ev.op == Op::MEASURE) {
    measuring_ = false;
    failed_measurement_ = !ev.ok;
  }
#endif
  if (ev.op == Op::MEASURE || ev.op == Op::LARGE || ev.op == Op::STILL)
    busy_ = false;
  if (!ev.ok)
    ESP_LOGW(TAG, "Camera operation %u failed", unsigned(ev.op));
  if (ev.ok && (ev.op == Op::MODE || ev.op == Op::WRITE)) {
    if (!pref_.save(&ev.settings) || !global_preferences->sync())
      ESP_LOGE(TAG, "Unable to persist camera settings");
  }
  for (int i = 0; i < 3; ++i)
    switches_[i]->publish_state(ev.settings.automatic[i]);
  for (int i = 0; i < 4; ++i) {
    auto *number = numbers_[i];
    const auto value = ev.settings.value(i);
    if (!number->has_state() || number->state != value)
      number->publish_state(value);
  }
#ifdef USE_GC2145_CAMERA_BENCH
  // Only count genuine normal-mode readbacks. Hardware can hold the saved
  // settings perfectly for several frames before Auto begins to move again.
  const bool valid = ev.ok && !measuring_ && ev.op != Op::LARGE && (!ev.holding || !ev.settings.any_auto());
  if (!valid || ev.op == Op::MODE || ev.op == Op::WRITE)
    settling_.reset();
  settled_->publish_state(valid && settling_.observe(ev.settings, millis()));
#endif
  if (ev.image) {
    std::shared_ptr<camera::CameraImage> image(ev.image);
    last_image_ = image;
    for (auto *listener : listeners_)
      listener->on_camera_image(image);
  }
}

void GC2145Camera::loop() {
  Event ev;
  while (xQueueReceive(events_, &ev, 0) == pdTRUE)
    publish_(ev);
  if (busy_ || !last_image_.expired())
    return;
  const uint8_t single = singles_.exchange(0);
  const uint8_t mask = single | streams_.load();
  if (mask && enqueue_({Op::STILL, single, mask}))
    busy_ = true;
}

bool GC2145Camera::configure_(framesize_t size, int mhz, pixformat_t format, const Settings &settings) {
  config_.frame_size = size;
  config_.pixel_format = format;
  config_.xclk_freq_hz = mhz * 1000000;
  config_.fb_count = format == PIXFORMAT_YUV422 ? 2 : 1;
  const auto err = esp_camera_reconfigure(&config_);
  auto *sensor = esp_camera_sensor_get();
  if (err != ESP_OK || !sensor || sensor->id.PID != GC2145_PID) {
    ESP_LOGE(TAG, "GC2145 init failed (%s, size %d)", esp_err_to_name(err), int(size));
    return false;
  }
  Registers regs(sensor);
  const auto vsync = static_cast<gpio_num_t>(config_.pin_vsync);
  // The classic ESP32 driver starts DMA on the VSYNC GPIO interrupt. Skip
  // the reset frame before DMA, saving one full single-buffer frame period.
  if (size == FRAMESIZE_UXGA && gpio_intr_disable(vsync) != ESP_OK)
    return false;
  // The GC2145 supplies YUYV even when the ESP32 DMA filter keeps only Y.
  if (format == PIXFORMAT_GRAYSCALE) {
    if (sensor->set_pixformat(sensor, PIXFORMAT_YUV422))
      return false;
    sensor->pixformat = PIXFORMAT_GRAYSCALE;
  }
  if (sensor->set_vflip(sensor, 1) || sensor->set_hmirror(sensor, 0) || !regs.apply(settings))
    return false;
  if (size == FRAMESIZE_96X96)
    return true;
  // On returning to the normal view, don't expose reset defaults or let a
  // subsequent write persist them while the last manual settings are latching.
  Settings actual;
  const int64_t deadline = esp_timer_get_time() + 2600000 + 500LL * settings.lines;
  do {
    if (regs.read(actual) && settings.matches_manual(actual))
      return size != FRAMESIZE_UXGA || gpio_intr_enable(vsync) == ESP_OK;
    vTaskDelay(pdMS_TO_TICKS(40));
  } while (esp_timer_get_time() < deadline);
  return false;
}

#ifdef USE_GC2145_CAMERA_BENCH
bool GC2145Camera::sample_(int duration_ms) {
  // AEC/AGC must not lift the black interval. At this readout 342 rows take one
  // frame. Restore all normal settings (including longer exposures) on exit.
  Settings fast = settings_.held();
  fast.lines = std::min<uint16_t>(fast.lines, 342);
  if (!configure_(FRAMESIZE_96X96, 20, PIXFORMAT_YUV422, fast))
    return false;
  uint64_t start = 0;
  int count = 0;
  // Flush frames acquired during sensor reset and the register latch delay.
  const uint64_t ready = esp_timer_get_time() + 300000;
  while (true) {
    auto *frame = esp_camera_fb_get();
    if (!frame)
      return false;
    const auto timestamp = frame_time(frame);
    const bool valid = frame->len == 96 * 96 * 2 && frame->format == PIXFORMAT_YUV422;
    if (valid && timestamp >= ready && !start)
      start = timestamp;
    const bool done = start && timestamp >= start + duration_ms * 1000ULL;
    if (valid && start && !done && count < MAX_SAMPLES) {
      samples_[count] = {timestamp / 1000, mean_y(frame->buf, frame->len)};
      count_.store(++count);
    }
    esp_camera_fb_return(frame);
    if (!valid || count == MAX_SAMPLES)
      return false;
    if (done)
      return true;
  }
}
#endif

camera::CameraImage *GC2145Camera::photo_(const Command &cmd) {
#ifdef USE_GC2145_CAMERA_BENCH
  const bool large = cmd.op == Op::LARGE;
#else
  constexpr bool large = false;
#endif
  const uint64_t requested = esp_timer_get_time();
  if (large) {
    // At UXGA RGB565 would need 3,840,000 contiguous bytes before JPEG
    // encoding. The ESP32 DMA filter can take just Y from the GC2145's YUYV.
    if (!configure_(FRAMESIZE_UXGA, 8, PIXFORMAT_GRAYSCALE, settings_.held()))
      return nullptr;
  }
  camera_fb_t *frame = nullptr;
  // A frame waiting in the driver can predate the request by hours.
  for (int i = 0; i < 3; ++i) {
    frame = esp_camera_fb_get();
    if (!frame)
      return nullptr;
    // For streams, use the frame acquired while sending the previous JPEG.
    // A one-shot request always waits for a new frame.
    if (frame_time(frame) >= requested ||
        (!large && cmd.value == 0 && frame_time(frame) + 1500000 >= requested))
      break;
    esp_camera_fb_return(frame);
    frame = nullptr;
  }
  if (!frame)
    return nullptr;
  auto image = std::make_unique<Image>(large ? API_MASK : cmd.index);
  const bool ok = frame->width == (large ? 1600 : 800) && frame->height == (large ? 1200 : 600) &&
                  frame->len == frame->width * frame->height * (large ? 1 : 2) &&
                  image->encode(frame, large ? 50 : 74, large ? cmd.value : 0);
  if (ok && !large && !resume_auto_at_ && settings_.mixed() && !adjust_auto_(frame))
    ESP_LOGW(TAG, "Auto adjustment failed");
  esp_camera_fb_return(frame);
  return ok ? image.release() : nullptr;
}

bool GC2145Camera::update_(const Command &cmd) {
  auto *sensor = esp_camera_sensor_get();
  if (!sensor || sensor->id.PID != GC2145_PID)
    return false;
  Registers regs(sensor);
  // Keep the user's Auto choices separate from the temporary hardware lock.
  // A queued freeze changes which loops resume, without starting them first.
  const bool holding = resume_auto_at_ != 0;
  // An automatic update already in the sensor pipeline can latch after AE
  // is disabled. Never adopt it as the manual setpoint on the next poll.
  auto refresh = [&]() {
    const Settings target = holding ? settings_.held() : settings_;
    Settings actual;
    if (!regs.read(actual))
      return false;
    if (!holding)
      settings_.refresh_auto(actual);
    if (target.matches_manual(actual))
      return true;
    if (!regs.apply(holding ? target : settings_))
      return false;
    const int64_t deadline = esp_timer_get_time() + 2000000 + 1000LL * settings_.lines;
    do {
      vTaskDelay(pdMS_TO_TICKS(40));
      if (regs.read(actual) && target.matches_manual(actual)) {
        if (!holding)
          settings_.refresh_auto(actual);
        return true;
      }
    } while (esp_timer_get_time() < deadline);
    return false;
  };
  if (!refresh())
    return false;
  if (cmd.op == Op::MODE) {
    Settings next = settings_;
    next.automatic[cmd.index] = cmd.value;
    if (!holding && !regs.apply(next))
      return false;
    settings_ = next;
    return holding || refresh();
  }
  if (cmd.op == Op::WRITE) {
    if (!settings_.writable(cmd.index) || !regs.write(cmd.index, cmd.value))
      return false;
    // Integration and gain are latched at frame boundaries. Do not acknowledge
    // (or save) the old reading obtained immediately after the SCCB write.
    Settings expected = holding ? settings_.held() : settings_;
    switch (cmd.index) {
      case LINES: expected.lines = cmd.value; break;
      case PRE_GAIN: expected.gain = cmd.value; break;
      case RED: expected.red = cmd.value; break;
      case BLUE: expected.blue = cmd.value; break;
    }
    Settings actual = settings_;
    const int64_t deadline = esp_timer_get_time() + 2000000 + 1000LL * settings_.lines;
    do {
      if (regs.read(actual) && expected.matches_manual(actual)) {
        settings_ = actual;
        return true;
      }
      vTaskDelay(pdMS_TO_TICKS(40));
    } while (esp_timer_get_time() < deadline);
    return false;
  }
  if (!holding && cmd.op == Op::POLL && settings_.mixed()) {
    auto *frame = esp_camera_fb_get();
    if (!frame)
      return false;
    const bool ok = adjust_auto_(frame);
    esp_camera_fb_return(frame);
    return ok;
  }
  return true;
}

bool GC2145Camera::adjust_auto_(const camera_fb_t *frame) {
  // Use the ordinary RGB565 frame for feedback, including during a stream.
  if (frame->format != PIXFORMAT_RGB565 || !frame->len || frame->len % 2)
    return false;
  uint64_t sum = 0;
  for (size_t i = 0; i < frame->len; i += 2) {
    const uint16_t rgb = (uint16_t(frame->buf[i]) << 8) | frame->buf[i + 1];
    sum += 77 * ((rgb >> 8) & 248) + 150 * ((rgb >> 3) & 252) + 29 * ((rgb << 3) & 248);
  }
  const float mean = float(sum) / (128 * frame->len);
  const bool ae = settings_.automatic[EXPOSURE];
  const int index = ae ? LINES : PRE_GAIN;
  const int level = next_level(settings_.value(index), mean, ae ? 1200 : 255);
  Registers regs(esp_camera_sensor_get());
  return regs.write(index, level);
}

void GC2145Camera::worker_() {
  // Only this task can reconfigure the camera. Never release a buffer to a
  // reinitialized driver or run the encoder on ESPHome's network loop.
  auto restore = [this] {
    // Reset starts with the GC2145's defaults. Latch and verify every saved
    // channel before reporting completion, including those normally automatic.
    if (!configure_(FRAMESIZE_SVGA, 10, PIXFORMAT_RGB565, settings_.held()))
      return false;
    resume_auto_at_ = esp_timer_get_time() + 1500000;
    return true;
  };
  bool ready = configure_(FRAMESIZE_SVGA, 10, PIXFORMAT_RGB565, settings_);
  for (;;) {
    Command cmd{Op::POLL};
    xQueueReceive(commands_, &cmd, pdMS_TO_TICKS(500));
    if (!ready)
      ready = restore();
    bool ok = ready && update_(cmd);
    camera::CameraImage *image = nullptr;
#ifdef USE_GC2145_CAMERA_BENCH
    if (ok && cmd.op == Op::MEASURE) {
      ok = sample_(cmd.value);
      ready = restore();
      ok = ok && ready;
    }
#endif
    if (ok && (cmd.op == Op::STILL || cmd.op == Op::LARGE)) {
      image = photo_(cmd);
      ok = image != nullptr;
    }
    Event event{cmd.op, settings_, ok, image, resume_auto_at_ != 0};
    xQueueSend(events_, &event, portMAX_DELAY);
    if (cmd.op == Op::LARGE)
      ready = restore();
    // Release only after the current command. A still that started during
    // the hold must finish on the pre-burst exposure, even with a slow frame.
    if (ready && resume_auto_at_ && esp_timer_get_time() >= resume_auto_at_) {
      Registers regs(esp_camera_sensor_get());
      if (regs.resume_auto(settings_))
        resume_auto_at_ = 0;
      else
        ESP_LOGW(TAG, "Failed to resume automatic controls, retrying");
    }
  }
}

}  // namespace esphome::gc2145_camera
