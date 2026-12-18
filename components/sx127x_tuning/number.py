"""Temporary receive-frequency offset relative to the configured station frequency."""

from esphome import automation
from esphome.components import sx127x
import esphome.config_validation as cv
from esphome.const import CONF_FREQUENCY, CONF_ID, CONF_SET_ACTION
from esphome.core import Lambda

from . import native_platform

DEPENDENCIES = ["sx127x"]
SET_FREQUENCY = "sx127x.set_frequency"


def _offset_action(config):
    # Convert the configured units once. Keep the centre in integer Hz so that
    # adding a small offset does not lose precision at UHF frequencies.
    config = dict(config)
    centre = int(config.pop(CONF_FREQUENCY))
    radio = config.pop("sx127x_id")
    config[CONF_SET_ACTION] = {
        SET_FREQUENCY: {
            CONF_ID: radio,
            CONF_FREQUENCY: Lambda(f"return {centre} + static_cast<int32_t>(x * 1000.0f);"),
        },
    }
    return config


if SET_FREQUENCY in automation.ACTION_REGISTRY:
    from esphome.components.template import number

    CONFIG_SCHEMA = cv.All(
        cv.Schema(
            {
                cv.Required(CONF_FREQUENCY): sx127x.validate_frequency,
                cv.Required("sx127x_id"): cv.string_strict,
            },
            extra=cv.ALLOW_EXTRA,
        ),
        _offset_action,
        number.CONFIG_SCHEMA,
    )
    FINAL_VALIDATE_SCHEMA = native_platform("number", "template")
else:
    def CONFIG_SCHEMA(config):
        return {}
