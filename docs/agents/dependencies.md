# Dependency Workarounds

Read for: Dependency upgrades, custom components and upstream workarounds.

These instructions supplement [AGENTS.md](../../AGENTS.md). Paths and YAML examples are
relative to the repository root unless stated otherwise.

## Backward Compatibility

Keep existing consumers working at their supported minimum. Prefer native support when the
builder provides it. Select each workaround independently and only for affected builds. Check
the capability directly where possible, or compare the resolved version of the dependency that
provides the fix. Account for explicit framework pins even when ESPHome defaults to a newer release.

Validate the same consumer at its minimum and on a release with native support. Check which path
each build selects, including any pinned dependencies. Retire a fallback once supported configurations no
longer need it. Follow the [package version rules](package-design.md#esphome-version-requirements)
for features that require a newer release.

## Dependency Workarounds

When a defect is traced to ESPHome, LibreTiny, PlatformIO, an SDK, or another dependency, do not
stop at identifying the upstream fault. Proactively evaluate workaround layers in this order:

1. Existing configuration or extension hooks
2. Application-level overrides
3. Linker wrapping, symbol aliases, and build flags
4. Small external components
5. Temporary dependency patches or forks

Prefer the narrowest reversible solution that keeps upstream dependencies unmodified. Verify the
mechanism against the relevant source and actual toolchain before recommending or implementing it.
Document the upstream issue, any version-specific assumptions, and how to remove the workaround
after an official fix becomes available.

### Pending: Retire October BL0937 Pulse Compensation

The [ESPHome 2026.11 pulse counter change](https://esphome.io/blog/2026/11/18/esphome-2026-11/)
selects one interrupt edge for an unfiltered single-edge counter. Earlier Beken builds can
count short inverted pulses twice. The counter belongs to ESPHome, so the builder version
selects the calibration even with a LibreTiny pin. When the library minimum reaches 2026.11,
remove `bl0937_beken`, its conditional include and the opt-ins. Retain the single-edge meter
values and check all five socket cases.

### Pending: Remove The Beken UART Read Guard

Monitor [LibreTiny issue #154](https://github.com/libretiny-eu/libretiny/issues/154) and
[PR #432](https://github.com/libretiny-eu/libretiny/pull/432). The shared Beken template loads
`bk72xx_uart_guard` to protect `SerialClass::read()` with saved/restored IRQ and FIQ masks.
It is required by the interrupt-unsafe receive ring in LibreTiny 1.13.0. Do not copy the ARMv5
mask implementation into the Realtek or Lightning templates.

Once ESPHome's selected LibreTiny release includes the upstream fix, verify the actual Serial
read and interrupt handling in that release, then remove the local read wrapper and linker flag
from the shared Beken layer. Validate and compile BK7231N and BK7238 consumers and check that
serial reads remain interrupt-safe.

### Pending: Remove The Beken OTA Packaging Workaround

The shared Beken template loads `bk72xx_ota_packaging` to select PyCryptodome in LibreTiny's
build environment. ltchiptool 4.15.0's PyAES backend adds a second AES padding layer, which
can trigger a BK7231N bootloader verification defect at a 4096-byte compressed-input boundary.
Track [ltchiptool PR #104](https://github.com/libretiny-eu/ltchiptool/pull/104) through merge
and the first [ltchiptool release](https://github.com/libretiny-eu/ltchiptool/releases) containing
the fix. Before removal, confirm the supported LibreTiny toolchain requires a fixed ltchiptool
version and check the version actually installed in its Python environment. Verify PyAES directly
and validate the 4096-byte OTA boundary in a clean ARM-host Beken build. Then remove the component,
its base-board registrations, validation references and this pending note. See the component README.

### Pending: Remove The Realtek Reboot Workaround

During ESPHome upgrades, check the LibreTiny version actually selected for RTL8720C builds.
[LibreTiny PR #397](https://github.com/libretiny-eu/libretiny/pull/397), released in 1.14.0,
changes `lt_reboot()` to call `sys_reset()`.

The [Realtek template](../../packages/boards/templates/base-board-libretiny-realtek.yaml)
currently sets `-Wl,--wrap=lt_reboot` and
`-Wl,--defsym=__wrap_lt_reboot=sys_reset` together. When making this conditional, keep both flags
on affected versions and omit both on fixed versions. Validate and compile a WBR3/RTL8720C
target such as `devices/fan-scheeair-nova-100.yaml` on both paths. Confirm the resolved framework
version and linker flags. Remove this note when the fallback is retired.

### Pending: Replace HomeOps BLE Keyboard Linker Wrappers

[HomeOps v0.8.0](https://github.com/HomeOps/esphome-blekeyboard/tree/v0.8.0) starts advertising
on boot and disconnect, falls back to open discovery and does not expose per-key send results.
The Android TV remote's `ble_keyboard_remote` wraps Bluedroid GAP start/stop at link time.
Only the bench build also wraps GATT indicate to count reports. These hooks apply to the
entire firmware. Keep the keyboard as its sole BLE
server. Retire the wrappers when upstream provides manual advertising control and report
results. Recheck silent boot and disconnect, directed reconnect, both timeouts and counters
with the host test and a paired device whenever upgrading HomeOps or ESP-IDF.

### Pending: GC2145 register controls and JPEG output

The GC2145 driver in `espressif/esp32-camera` 2.1.7 has stub exposure, gain and white
balance setters. The [camera component](../../components/gc2145_camera/) uses raw registers
and a bounded callback sink because `frame2jpg()` truncates large images at 128 KiB.
Revisit these workarounds when upgrading the driver. Before replacing them, verify
manual readback and brightness across mode changes, and decode a full large still.
