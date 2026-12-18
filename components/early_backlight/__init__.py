"""Enable the native startup write on builders that support it."""

from esphome.components import light
import esphome.config_validation as cv
from esphome.const import CONF_LIGHT_ID
import esphome.final_validate as fv

DEPENDENCIES = ["light"]

CONFIG_SCHEMA = cv.Schema({cv.Required(CONF_LIGHT_ID): cv.use_id(light.LightState)})


def FINAL_VALIDATE_SCHEMA(config):
    if hasattr(light, "CONF_WRITE_ON_SETUP"):
        backlight = fv.get_declaring_config(config[CONF_LIGHT_ID])
        backlight[light.CONF_WRITE_ON_SETUP] = True
