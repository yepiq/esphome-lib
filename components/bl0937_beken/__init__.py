"""Select the profile's BL0937 settings for ESPHome's old Beken pulse counter."""

from esphome.components.hlw8012.sensor import CONF_CF_PIN, CONF_CF1_PIN, HLW8012Component
import esphome.config_validation as cv
from esphome.const import (
    CONF_CURRENT,
    CONF_CURRENT_RESISTOR,
    CONF_FILTERS,
    CONF_INVERTED,
    CONF_MODEL,
    CONF_MULTIPLY,
    CONF_SENSOR_ID,
    CONF_VOLTAGE_DIVIDER,
    __version__,
)
import esphome.final_validate as fv

DEPENDENCIES = ["bk72xx", "sensor"]
CONF_CALIBRATION = "calibration"
CONF_CURRENT_MULTIPLY = "current_multiply"
CONFIG_SCHEMA = cv.Schema(
    {
        cv.Required(CONF_SENSOR_ID): cv.use_id(HLW8012Component),
        cv.Required(CONF_CALIBRATION): cv.Schema(
            {
                cv.Required(CONF_VOLTAGE_DIVIDER): cv.positive_float,
                cv.Optional(CONF_CURRENT_RESISTOR): cv.resistance,
                cv.Required(CONF_CURRENT_MULTIPLY): cv.positive_float,
            }
        ),
    }
)


def FINAL_VALIDATE_SCHEMA(config):
    full = fv.full_config.get()
    path = full.get_path_for_id(config[CONF_SENSOR_ID])
    meter = full.get_config_for_path(path[:-1])
    if meter[CONF_MODEL] != "BL0937" or not all(
        meter[pin][CONF_INVERTED] for pin in (CONF_CF_PIN, CONF_CF1_PIN)
    ):
        raise cv.Invalid("Beken calibration requires a BL0937 with inverted CF and CF1")

    # Before ESPHome 2026.11 both edges of short inverted pulses could count.
    # The change in measured frequency depends on the board and channel.
    if cv.Version.parse(__version__) < cv.Version(2026, 11, 0):
        filters = meter.get(CONF_CURRENT, {}).get(CONF_FILTERS, [])
        if not filters or CONF_MULTIPLY not in filters[0]:
            raise cv.Invalid("Beken calibration requires a leading current multiplier")
        calibration = config[CONF_CALIBRATION]
        meter[CONF_VOLTAGE_DIVIDER] = calibration[CONF_VOLTAGE_DIVIDER]
        if CONF_CURRENT_RESISTOR in calibration:
            meter[CONF_CURRENT_RESISTOR] = calibration[CONF_CURRENT_RESISTOR]
        filters[0][CONF_MULTIPLY] = calibration[CONF_CURRENT_MULTIPLY]
