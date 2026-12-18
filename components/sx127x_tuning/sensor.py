"""Optional native SX127x noise floor sensor (ESPHome 2026.12+)."""

from importlib.util import find_spec

from . import native_platform

DEPENDENCIES = ["sx127x"]

if find_spec("esphome.components.sx127x.sensor") is not None:
    from esphome.components.sx127x.sensor import CONFIG_SCHEMA

    FINAL_VALIDATE_SCHEMA = native_platform("sensor", "sx127x")
else:
    # No ID or entity on builders without the platform.
    def CONFIG_SCHEMA(config):
        return {}
