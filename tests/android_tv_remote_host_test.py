"""Run the actual Android TV remote controller against a clock and Bluetooth double."""

import os
from pathlib import Path
import subprocess
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]


def main():
    device = yaml.load((ROOT / "devices/android-tv-remote.yaml").read_text(), Loader=yaml.BaseLoader)
    actions = {a["action"]: a["variables"] for a in device["api"]["actions"]}
    assert actions["send_channel"] == {
        "channel": "string", "gap_ms": {"type": "int", "default": "150"},
        "ok": {"type": "bool", "default": "true"},
    }
    assert actions["burst"] == {"key": "string", "count": "int", "interval_ms": "int"}
    assert device["number"][0]["initial_value"] == "8"
    with tempfile.TemporaryDirectory(prefix="tv-remote-host-") as directory:
        # The test provides only the SDK types and calls the controller uses.
        for header in ("components/ble_keyboard/ble_keyboard", "components/button/button",
                       "components/number/number", "components/sensor/sensor",
                       "core/helpers", "core/hal", "core/log"):
            path = Path(directory) / "esphome" / (header + ".h")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        binary = Path(directory) / "remote-test"
        subprocess.run([os.environ.get("CXX", "clang++"), "-std=c++17",
                        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                        "-I", directory, "-I", ROOT / "components/ble_keyboard_remote",
                        ROOT / "tests/android_tv_remote_host_test.cpp", "-o", binary], check=True)
        subprocess.run([binary], check=True)


if __name__ == "__main__":
    main()
