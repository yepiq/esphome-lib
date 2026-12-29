#include "ble_keyboard_remote.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"

#include <algorithm>
#include <cstring>

// HomeOps v0.8.0 prepares the HID payload and per-slot random address on boot and
// disconnect. Keep that setup, but suppress its asynchronous starts AND its
// two-second directed-to-open fallback. Only explicit windows use the real API.
extern "C" {
esp_err_t __real_esp_ble_gap_start_advertising(esp_ble_adv_params_t *);
esp_err_t __real_esp_ble_gap_stop_advertising();
esp_err_t __wrap_esp_ble_gap_start_advertising(esp_ble_adv_params_t *) { return ESP_OK; }
esp_err_t __wrap_esp_ble_gap_stop_advertising() { return ESP_OK; }

}

#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
extern "C" esp_err_t __real_esp_ble_gatts_send_indicate(esp_gatt_if_t, uint16_t, uint16_t, uint16_t, uint8_t *, bool);

// Only synchronous HID calls inside send_ count. The first report is key-down,
// followed by an all-zero release. The keyboard may suppress both as a duplicate.
struct ReportResult {
  bool sent{false};
  bool release_failed{false};
};
static thread_local ReportResult *active_press = nullptr;

extern "C" esp_err_t __wrap_esp_ble_gatts_send_indicate(esp_gatt_if_t iface, uint16_t conn, uint16_t handle,
                                                       uint16_t len, uint8_t *data, bool confirm) {
  const auto result = __real_esp_ble_gatts_send_indicate(iface, conn, handle, len, data, confirm);
  if (active_press != nullptr && data != nullptr && len != 0) {
    if (std::any_of(data, data + len, [](uint8_t b) { return b != 0; }))
      active_press->sent = result == ESP_OK;
    else
      active_press->release_failed = result != ESP_OK;
  }
  return result;
}
#endif

namespace esphome::ble_keyboard_remote {

static const char *const TAG = "tv_remote";

void Remote::stop_advertising_() {
  if (this->window_ms_ == 0)
    return;
  if (!this->keyboard_->is_connected() && __real_esp_ble_gap_stop_advertising() != ESP_OK) {
    ESP_LOGW(TAG, "Advertising stop failed, retrying");
    return;
  }
  this->window_ms_ = 0;
  ESP_LOGI(TAG, "Advertising window closed");
}

void Remote::advertise_(bool pairing, uint32_t duration_ms) {
  if (this->keyboard_->is_connected())
    return;
  const auto &host = this->keyboard_->get_host_slot(0);
  if (!pairing && !host.occupied) {
    ESP_LOGW(TAG, "No saved TV. Press Pair TV first");
    return;
  }
  this->stop_advertising_();
  if (this->window_ms_ || this->keyboard_->is_connected())
    return;

  esp_ble_adv_params_t params{};
  params.adv_int_min = 0x20;
  params.adv_int_max = 0x40;
  params.own_addr_type = BLE_ADDR_TYPE_RANDOM;
  params.channel_map = ADV_CHNL_ALL;
  params.adv_type = ADV_TYPE_IND;
  if (!pairing) {
    // Low-duty directed advertising can last longer than the 1.28 s high-duty
    // limit. Never fall back to general discovery in a wake window.
    params.adv_type = ADV_TYPE_DIRECT_IND_LOW;
    params.peer_addr_type = host.addr_type;
    memcpy(params.peer_addr, host.addr, sizeof(params.peer_addr));
    // Android may rotate its private address. Prefer its stored identity.
    esp_ble_bond_dev_t bond{};
    int count = 1;
    if (esp_ble_get_bond_device_list(&count, &bond) == ESP_OK && count == 1 &&
        memcmp(bond.bd_addr, host.addr, sizeof(host.addr)) == 0 && (bond.bond_key.key_mask & ESP_LE_KEY_PID)) {
      const auto &identity = bond.bond_key.pid_key;
      params.peer_addr_type = identity.addr_type;
      memcpy(params.peer_addr, identity.static_addr, sizeof(params.peer_addr));
    }
  }
  if (__real_esp_ble_gap_start_advertising(&params) != ESP_OK) {
    ESP_LOGW(TAG, "Cannot start advertising");
    return;
  }
  this->window_start_ = millis();
  this->window_ms_ = duration_ms;
  ESP_LOGI(TAG, "%s window opened for %u s", pairing ? "Pairing" : "Connect", (unsigned) (duration_ms / 1000));
}

void Remote::pair() { this->advertise_(true, 120000); }

void Remote::connect() { this->advertise_(false, uint32_t(this->window_->state) * 1000); }

void Remote::unpair() {
  this->cancel();
  this->stop_advertising_();
  this->keyboard_->forget_all_hosts();
}

#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
void Remote::reset_counts() {
  this->sent_count_ = this->missed_count_ = 0;
  this->sent_->publish_state(0);
  this->missed_->publish_state(0);
}
#endif

void Remote::send_(const std::string &action) {
#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
  ReportResult report;
  if (this->connected_()) {
    active_press = &report;
    this->keyboard_->execute_action(action);
    active_press = nullptr;
  }
  if (report.sent)
    this->sent_->publish_state(++this->sent_count_);
  else
    this->missed_->publish_state(++this->missed_count_);
  if (report.release_failed)
    ESP_LOGW(TAG, "Key release failed");
#else
  if (this->connected_())
    this->keyboard_->execute_action(action);
#endif
}

void RemoteKey::press_action() {
  if (this->action_ == "power" && !this->parent_->connected_())
    this->parent_->connect();
  else
    this->parent_->send_(this->action_);
}

void Remote::add_key(RemoteKey *key, const char *name, const char *action) {
  key->parent_ = this;
  key->name_ = name;
  key->action_ = action;
  this->keys_.push_back(key);
}

static std::string normalize(std::string name) {
  for (auto &ch : name) {
    if (ch >= 'A' && ch <= 'Z')
      ch += 'a' - 'A';
    else if (ch == '_' || ch == '-')
      ch = ' ';
  }
  if (name.size() == 1 && name[0] >= '0' && name[0] <= '9')
    return "digit " + name;
  return name;
}

RemoteKey *Remote::find_key_(const std::string &name) {
  const auto wanted = normalize(name);
  for (auto *key : this->keys_)
    if (normalize(key->name_) == wanted)
      return key;
  return nullptr;
}

#ifdef USE_BLE_KEYBOARD_REMOTE_BENCH
void Remote::burst(const std::string &key, int count, int interval_ms) {
  if (this->remaining_ || !this->connected_() || key.empty() || key.size() > 32 ||
      count < 1 || count > 10000 || interval_ms < 1 || interval_ms > 60000) {
    ESP_LOGW(TAG, "Burst rejected (busy, disconnected or invalid parameters)");
    return;
  }
  this->sequence_[0] = this->find_key_(key);
  if (this->sequence_[0] == nullptr) {
    ESP_LOGW(TAG, "Unknown remote key");
    return;
  }
  this->start_(count, interval_ms, true);
}
#endif

void Remote::send_channel(const std::string &channel, int gap_ms, bool ok) {
  if (this->remaining_ || !this->connected_() || channel.empty() || channel.size() > 6 ||
      channel.find_first_not_of("0123456789") != std::string::npos || gap_ms < 0 || gap_ms > 60000) {
    ESP_LOGW(TAG, "Channel rejected (busy, disconnected or invalid parameters)");
    return;
  }
  size_t count = 0;
  for (char digit : channel)
    this->sequence_[count++] = this->find_key_(std::string(1, digit));
  if (ok)
    this->sequence_[count++] = this->find_key_("OK");
  if (std::find(this->sequence_, this->sequence_ + count, nullptr) != this->sequence_ + count) {
    ESP_LOGW(TAG, "Missing channel key");
    return;
  }
  this->start_(count, gap_ms, false);
}

void Remote::start_(int count, int spacing_ms, bool burst) {
  this->remaining_ = count;
  this->index_ = 0;
  this->spacing_ms_ = spacing_ms;
  this->burst_ = burst;
  this->next_ms_ = millis();
}

void Remote::cancel() {
  this->remaining_ = 0;
  this->fast_loop_.stop();
}

void Remote::loop() {
  const uint32_t now = millis();
  if (this->window_ms_ && (this->keyboard_->is_connected() || now - this->window_start_ >= this->window_ms_))
    this->stop_advertising_();
  if (!this->remaining_)
    return;
  if (!this->connected_()) {
    this->cancel();
    return;
  }
  const int32_t until = int32_t(this->next_ms_ - now);
  if (until > 0) {
    if (until <= 25)
      this->fast_loop_.start();
    return;
  }
  // HomeOps holds keys synchronously for 30 or 50 ms. Burst intervals are
  // start-to-start, while a channel gap starts after the preceding release.
  this->send_(this->sequence_[this->index_]->action_);
  if (--this->remaining_ == 0) {
    this->cancel();
    return;
  }
  if (!this->burst_)
    ++this->index_;
  const auto released = millis();
  this->next_ms_ = (this->burst_ ? now : released) + this->spacing_ms_;
  if (int32_t(this->next_ms_ - released) <= 25)
    this->fast_loop_.start();
  else
    this->fast_loop_.stop();
}

}  // namespace esphome::ble_keyboard_remote
