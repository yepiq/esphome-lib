#include <cassert>
#include "../components/gc2145_camera/controls.h"

using namespace esphome::gc2145_camera;

struct Sensor {
  int regs[256]{};
  int get_reg(Sensor *, int addr, int mask) { return regs[addr] < 0 ? -1 : regs[addr] & mask; }
  int set_reg(Sensor *, int addr, int mask, int value) {
    regs[addr] = (regs[addr] & ~mask) | (value & mask);
    return 0;
  }
};

int main() {
  Sensor sensor;
  Registers regs(&sensor);
  Settings state;
  sensor.regs[3] = 0xe0;
  sensor.regs[0x82] = 0xfd;
  sensor.regs[0xb6] = 0x80;
  assert(regs.apply(state));
  assert(sensor.regs[0x82] == 0xff && sensor.regs[0xb6] == 0x81);
  assert(!state.writable(LINES) && !state.writable(PRE_GAIN));
  assert(!state.writable(RED) && !state.writable(BLUE));

  // The reset defaults are legal readings in normal automatic operation, but
  // must never satisfy the post-burst restore check or be frozen in place.
  Settings before;
  before.lines = 87;
  before.gain = 34;
  before.red = 78;
  before.blue = 88;
  before.column = 0;
  const Settings held = before.held();
  for (int reset_lines : {16, 1122}) {
    Settings reset = before;
    reset.lines = reset_lines;
    assert(before.matches_manual(reset));
    assert(!held.matches_manual(reset));
  }
  // The driver starts with column gain enabled. After AEC has adapted to
  // white it can be disabled even with the same four user-facing numbers.
  Settings reset_gain = held;
  reset_gain.column = 1;
  assert(!held.matches_manual(reset_gain));
  sensor.regs[0x25] = 0x81;
  assert(regs.apply(held));
  assert(sensor.regs[0x25] == 0x80);
  assert(sensor.regs[0xb6] == 0x80 && sensor.regs[0x82] == 0xfd);
  Settings restored;
  assert(regs.read(restored) && held.matches_manual(restored));
  assert(restored.column == 0);
  assert(regs.resume_auto(before));
  assert(sensor.regs[0xb6] == 0x81 && sensor.regs[0x82] == 0xff);
  before.automatic[EXPOSURE] = false;
  assert(regs.resume_auto(before));
  assert(sensor.regs[0xb6] == 0x80 && sensor.regs[0x82] == 0xff);
  assert(regs.read(restored) && restored.lines == 87);
  assert(regs.apply(state));
  assert(sensor.regs[0x25] == 0x81);

  Settling settling;
  assert(!settling.observe(before, 0));
  assert(!settling.observe(before, 500));
  assert(settling.observe(before, 3000));
  settling.reset();  // No pre-burst history may count toward the next window.
  before.automatic[EXPOSURE] = true;
  assert(!settling.observe(before, 5000));
  assert(!settling.observe(before, 8500));  // Only two observations.
  before.lines += 2;
  assert(settling.observe(before, 9000));
  before.lines += 2;  // Cumulative change exceeds the tolerance.
  assert(!settling.observe(before, 9500));
  before.red += 3;
  assert(!settling.observe(before, 10500));
  assert(!settling.observe(before, 13000));
  assert(settling.observe(before, 13500));
  before.column = 1;
  assert(!settling.observe(before, 13501));
  assert(settling.observe(held, 13501));  // Verified manual settings need no convergence.
  assert(!settling.observe(before, 13502));

  // Freeze what the hardware selected, including the two unexposed channels.
  sensor.regs[0xb2] = 93;
  sensor.regs[0xb4] = 70;
  assert(regs.read(state));
  assert(state.lines == 486 && state.post == 93 && state.green == 70);
  state.automatic[GAIN] = false;
  Settings pending = state;
  pending.lines = 105;
  pending.gain = 78;
  pending.post = 44;
  pending.column = 0;
  state.refresh_auto(pending);
  assert(state.lines == 105 && state.gain == 32 && state.post == 93 && state.column == 1);
  assert(state.mixed() && regs.apply(state));
  assert(sensor.regs[0xb6] == 0x80 && !state.writable(LINES) && state.writable(PRE_GAIN));
  state.automatic[EXPOSURE] = state.automatic[WHITE_BALANCE] = false;
  pending.lines = 300;
  pending.red = 112;
  state.refresh_auto(pending);
  assert(state.lines == 105 && state.red == 64 && state.green == 70);
  assert(state.writable(RED) && state.writable(BLUE) && !state.mixed());
  sensor.regs[0xb2] = sensor.regs[0xb4] = 0;
  assert(regs.apply(state));
  assert(sensor.regs[0x82] == 0xfd && sensor.regs[0xb6] == 0x80);
  Settings actual;
  assert(regs.read(actual) && state.matches_manual(actual));

  for (auto channel : {LINES, PRE_GAIN, RED, BLUE}) {
    const int maximum = channel == LINES ? 8191 : 255;
    assert(!regs.write(channel, -1) && !regs.write(channel, maximum + 1));
    for (int value : {0, 1, maximum}) {
      assert(regs.write(channel, value) && regs.read(actual));
      assert(actual.value(channel) == value);
    }
  }
  assert(sensor.regs[3] == 0xff && !state.matches_manual(actual));
  sensor.regs[0xb3] = -1;
  assert(!regs.read(state));

  assert(next_level(100, 0, 255) == 125);
  assert(next_level(100, 112, 255) == 100);
  assert(next_level(100, 255, 255) == 75);
  assert(next_level(255, 10, 255) == 255);
  const uint8_t black[]{0, 255, 0, 255}, white[]{255, 0, 255, 0}, mixed[]{0, 8, 255, 17};
  assert(mean_y(black, sizeof(black)) == 0);
  assert(mean_y(white, sizeof(white)) == 255);
  assert(mean_y(mixed, sizeof(mixed)) == 127.5f);
}
