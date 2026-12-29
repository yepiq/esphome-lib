#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>

namespace esphome::gc2145_camera {

// Page 0 of the GalaxyCore GC2145 register map (sections CISCTL, ISP, Gain and AEC).
enum Auto : uint8_t { EXPOSURE, GAIN, WHITE_BALANCE };
enum Control : uint8_t { LINES, PRE_GAIN, RED, BLUE };

// Original preference layout. Older builds did not save the column selector.
struct SettingsV1 {
  uint16_t lines{486};
  uint8_t gain{32}, post{64}, red{64}, green{64}, blue{64};
  bool automatic[3]{true, true, true};
};

struct Settings : SettingsV1 {
  uint8_t column{1};  // esp32-camera 2.1.7 GC2145 reset setting, page 0 register 0x25

  Settings held() const {
    Settings copy = *this;
    for (auto &mode : copy.automatic)
      mode = false;
    return copy;
  }

  bool mixed() const { return automatic[EXPOSURE] != automatic[GAIN]; }
  bool any_auto() const { return automatic[EXPOSURE] || automatic[GAIN] || automatic[WHITE_BALANCE]; }
  bool matches_manual(const Settings &other) const {
    return (automatic[EXPOSURE] || lines == other.lines) &&
           (automatic[GAIN] || (gain == other.gain && post == other.post && column == other.column)) &&
           (automatic[WHITE_BALANCE] || (red == other.red && green == other.green && blue == other.blue));
  }
  void refresh_auto(const Settings &actual) {
    if (automatic[EXPOSURE])
      lines = actual.lines;
    if (automatic[GAIN]) {
      gain = actual.gain;
      post = actual.post;
      column = actual.column;
    }
    if (automatic[WHITE_BALANCE]) {
      red = actual.red;
      green = actual.green;
      blue = actual.blue;
    }
  }
  bool writable(unsigned index) const { return !automatic[std::min<unsigned>(index, WHITE_BALANCE)]; }
  uint16_t value(unsigned index) const {
    const uint16_t values[]{lines, gain, red, blue};
    return values[index];
  }
};

// Compare to the start of the window so a slow ramp cannot look stable just
// because each individual step is small. Tolerate register quantization.
class Settling {
 public:
  void reset() { observations_ = 0; }
  bool observe(const Settings &s, uint32_t now) {
    if (!s.any_auto()) {
      reset();
      return true;
    }
    if (!observations_ || std::abs(int(s.lines) - reference_.lines) > std::max(1, reference_.lines * 3 / 100) ||
        s.column != reference_.column || std::abs(s.gain - reference_.gain) > 1 || std::abs(s.post - reference_.post) > 1 ||
        std::abs(s.red - reference_.red) > 2 || std::abs(s.green - reference_.green) > 2 ||
        std::abs(s.blue - reference_.blue) > 2) {
      reference_ = s;
      since_ = now;
      observations_ = 1;
      return false;
    }
    if (observations_ < 3)
      ++observations_;
    return observations_ >= 3 && now - since_ >= 3000;
  }

 private:
  Settings reference_;
  uint32_t since_{};
  uint8_t observations_{};
};

// YUYV, not RGB luminance or compressed bytes. The sum fits for the entire 2 MP sensor.
inline float mean_y(const uint8_t *data, size_t length) {
  uint32_t sum = 0;
  for (size_t i = 0; i < length; i += 2)
    sum += data[i];
  return float(sum) / (length / 2);
}

// The sensor has one AEC bit for both integration and digital gain. When just one
// is automatic, adjust only that register using the frame's mean Y. The deadband
// and bounded changes keep a single dark frame from driving it to maximum.
inline int next_level(int level, float mean, int maximum) {
  if (mean >= 108 && mean <= 116)
    return level;
  const float ratio = std::clamp(112.0f / std::max(mean, 1.0f), 0.75f, 1.25f);
  const int step = std::max(1, int(level * std::abs(ratio - 1.0f) + 0.5f));
  return std::clamp(level + (ratio > 1 ? step : -step), 1, maximum);
}

template<class Sensor> class Registers {
 public:
  explicit Registers(Sensor *sensor) : sensor_(sensor) {}

  bool read(Settings &s) {
    if (!write_(0xfe, 0))
      return false;
    int high = get_(3), low = get_(4);
    // Avoid a torn 13-bit exposure sample if AEC crossed a 256-line boundary.
    const int check = get_(3);
    if ((high | low | check) < 0)
      return false;
    if (high != check) {
      high = check;
      low = get_(4);
    }
    const int column = get_(0x25), pre = get_(0xb1), post = get_(0xb2), r = get_(0xb3), g = get_(0xb4), b = get_(0xb5);
    if ((high | low | column | pre | post | r | g | b) < 0)
      return false;
    s.lines = ((high & 31) << 8) | low;
    s.column = column & 1;
    s.gain = pre;
    s.post = post;
    s.red = r;
    s.green = g;
    s.blue = b;
    return true;
  }

  bool apply(const Settings &s) {
    // AEC also switches column gain. Restore it with the loop stopped or
    // a sensor reset can brighten a locked scene at identical digital gains.
    return write_(0xfe, 0) && write_(0xb6, 0, 1) && write_(0x82, 0, 2) &&
           write_(0x25, s.column, 1) && write(LINES, s.lines) && write(PRE_GAIN, s.gain) && write_(0xb2, s.post) &&
           write(RED, s.red) && write_(0xb4, s.green) && write(BLUE, s.blue) && resume_auto(s);
  }

  bool resume_auto(const Settings &s) {
    return write_(0xb6, s.automatic[EXPOSURE] && s.automatic[GAIN], 1) &&
           write_(0x82, s.automatic[WHITE_BALANCE] ? 2 : 0, 2);
  }

  bool write(unsigned index, int value) {
    switch (index) {
      case LINES:
        return value >= 0 && value <= 8191 && write_(3, value >> 8, 31) && write_(4, value & 255);
      case PRE_GAIN:
      case RED:
      case BLUE:
        return value >= 0 && value <= 255 && write_(index == PRE_GAIN ? 0xb1 : index == RED ? 0xb3 : 0xb5, value);
      default:
        return false;
    }
  }

 private:
  Sensor *sensor_;
  int get_(int address) { return sensor_->get_reg(sensor_, address, 255); }
  bool write_(int address, int value, int mask = 255) {
    return sensor_->set_reg(sensor_, address, mask, value) == 0;
  }
};

}  // namespace esphome::gc2145_camera
