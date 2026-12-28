"""Register only HID keys for sequences, never management buttons."""

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import button
from esphome.components.ble_keyboard.button import validate_action
from esphome.const import CONF_ACTION, CONF_NAME

from . import Remote, remote_ns

DEPENDENCIES = ["ble_keyboard_remote"]
RemoteKey = remote_ns.class_("RemoteKey", button.Button)


def key_action(value):
    action = validate_action(value)
    if action.startswith(("combo:", "consumer:")) or action in (
        "volume_up", "volume_down", "mute", "play_pause", "power"
    ):
        return action
    raise cv.Invalid("Expected a single remote key")


CONFIG_SCHEMA = button.button_schema(RemoteKey).extend({
    cv.GenerateID("remote_id"): cv.use_id(Remote),
    cv.Required(CONF_ACTION): key_action,
})


async def to_code(config):
    parent = await cg.get_variable(config["remote_id"])
    var = await button.new_button(config)
    cg.add(parent.add_key(var, config[CONF_NAME], config[CONF_ACTION]))
