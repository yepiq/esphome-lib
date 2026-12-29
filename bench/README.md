# Bench firmware

These firmware entry points extend the corresponding [devices](../devices/README.md) for
unattended tests through the native ESPHome API. Include one bench file per node. It already
includes the device, board and networking. Uptime is elapsed seconds and no Home Assistant
clock is required. OTA and mDNS stay enabled.

Use ESPHome 2026.11.0 or later with `wifi_ssid` and `wifi_password` in your dashboard
`secrets.yaml`. Keep your installed node name and board-specific settings when updating.
Use a trusted LAN. API access and OTA are unauthenticated by default.

## ESP32-CAM

[bench/esp32-cam.yaml](esp32-cam.yaml) extends the [GC2145 camera](../devices/README.md#esp32-cam)
with raw brightness measurements, high-resolution capture, frame timestamps and a stability
indicator. Aim using the web stream on port 8080 or snapshots on port 8081. Close the
stream before testing. Only one capture mode runs at once and HTTP requests can time out
during a measurement.

```yaml
substitutions:
  name: bench-camera
  friendly_name: Bench Camera

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - bench/esp32-cam.yaml
```

### Monitor tests over the native API

The [Python client](../examples/esp32_cam.py) requires Python 3.11+ and `aioesphomeapi` with
action responses. Run from the repository root with the board's hostname or IP address.

```sh
python examples/esp32_cam.py bench-camera.local --still normal.jpg
python examples/esp32_cam.py bench-camera.local --brightness 30000
python examples/esp32_cam.py bench-camera.local --large text.jpg
```

- `await camera.brightness(ms)` returns pairs of device uptime in milliseconds and mean
  brightness (0–255). Aim the centre of the frame at the monitor. The GC2145's fast 96×96
  mode sees only the central 288×288 sensor pixels. It samples every Y byte of YUV422
  without encoding JPEGs. The 20 MHz mode measured about 29 frames/s on the test unit.
  The sensor holds gain and white balance and limits exposure to 342 lines for the burst.
  Clock and readout changes affect brightness, so use a baseline from the same burst.
- Call `measure_brightness(duration_ms)` with 1–30000 ms and use its returned `job` in
  `brightness_result(job, offset)`. Begin at offset 0. Append each page of up to 32
  `samples`, advancing the offset by the number received. Finish when `done` is true and
  the offset equals `count`. Poll during capture or read afterwards. Only the latest
  job is retained. Check for `error` on every response. Allow time for mode changes
  before and after the requested interval.
- `await camera.still(large=True)` calls `large_still()` and matches its job to the next
  1600×1200 grayscale JPEG on the ordinary native camera subscription. The ESP32 retains
  just the Y channel to fit the frame in PSRAM. Allow about five seconds, longer for
  complex images, long exposures or slow Wi-Fi. Normal captures resume automatically.
- Every JPEG, including HTTP and stream frames, starts with SOI followed by a COM segment
  containing `capture_ms=<uptime> job=<id>`. The timestamp is the driver's frame start
  in milliseconds since boot. Job 0 denotes an ordinary frame. The client's `capture_info`
  reads both values. Check the diagnostic `Reset Reason` if uptime starts over.

### Taking a picture or locking controls after a burst

The camera returns `done: true` on a successful burst only after switching back to 800×600
and reading back the pre-burst exposure, gain and white balance. The camera holds these
settings for at least 1.5 seconds after restoration, even if the Auto switches are on.
The hold starts on the device, so poll during capture and act promptly when it finishes.
The extra time to restore the sensor is outside the requested measurement interval.
The readback includes the GC2145 column-gain selector. This prevents a mode change from
silently increasing brightness while the four visible numbers remain unchanged.

- To reuse the previous calibration, call `await camera.still()` or turn off the Auto switches
  immediately after `await camera.brightness(ms)`. A capture that starts during the hold
  finishes before automatic adjustment resumes. You can also lock before starting a burst
  if you need to keep those values indefinitely.
- To let the sensor adjust to the new scene, call `await camera.wait_settled(timeout=30)`.
  The native binary sensor `Settled` and the live `settled` field of `brightness_result`
  report control stability. With Auto enabled they remain false during restoration and
  the hold. After automatic adjustment resumes, at least three readings over at least
  three seconds must stay near the first reading in the window. Tolerances are 3% of
  exposure (minimum one line), one gain step and two steps per white balance channel.
  Further drift starts a new window. With every channel locked, verified readback suffices.
  Changing light can prevent settling, so handle the timeout in the test script.

### Locking a reference scene

See the [shared camera controls](../devices/README.md#calibrating-and-locking-the-camera)
for register units and persistence. Start with the automatic switches enabled.

```python
from examples.esp32_cam import Camera

async def lock_camera(host):
    async with Camera(host) as camera:
        await camera.wait_settled()
        for name in ("Auto Exposure", "Auto Gain", "Auto White Balance"):
            await camera.set(name, False)
        await camera.set("Exposure", 200)
        return await camera.still()
```

## Android TV Remote

[bench/android-tv-remote.yaml](android-tv-remote.yaml) extends the
[Android TV remote](../devices/README.md#android-tv-remote) with timed key sequences and
send counters. The Bluetooth name remains **Android TV Remote**. For a new host press
**Pair TV** and complete pairing on the TV. With a saved bond press **Connect** and
wait for **TV Connected**. Use native API button commands for individual keys.

```yaml
substitutions:
  name: bench-remote
  friendly_name: Bench Remote

packages:
  - url: https://github.com/yepiq/esphome-lib
    ref: main
    refresh: 0d
    files:
      - bench/android-tv-remote.yaml
```

Use `burst` to repeat one key 1–10000 times. The ESP32 schedules the presses locally.
`interval_ms` is the requested time between press starts (1–60000 ms). Actual intervals
depend on the main loop and the key hold time, about 30 ms for keyboard keys and 50 ms
for consumer and power keys. Use the button name, such as `OK`, `Up`, `Channel Up` or
`Digit 7`. Case is ignored, underscores and hyphens stand for spaces, and `"7"` also
works. Management buttons such as **Unpair TV** are excluded.

With a connected `aioesphomeapi` client, discover the actions by name and supply all
arguments explicitly, including the optional arguments to `send_channel`.

```python
_, actions = await api.list_entities_services()
services = {a.name: a for a in actions}
await api.execute_service(services["burst"], {"key": "Up", "count": 10, "interval_ms": 200})
```

Only one sequence runs at a time. Both actions reject invalid, busy or disconnected
requests with a log warning. A disconnect cancels outstanding presses.

For a loss test, wait for **TV Connected**, press **Reset Keys Sent** and check both
counters are zero. Run one sequence without other button presses. Compare the final
**Keys Sent** with the key-down events on Android. This counter measures reports accepted
by the local Bluetooth stack. It cannot confirm delivery to Android. **Keys Not Sent**
counts attempted presses that failed or were suppressed, including individual key presses
while disconnected. Rejected sequences, cancelled tails and advertising requests do not
count as attempts. A failed key release logs a warning. Both counters reset on reboot.
