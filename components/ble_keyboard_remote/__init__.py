"""Single-host controls for HomeOps ble_keyboard on Bluedroid."""

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import number, sensor
from esphome.components.ble_keyboard import BleKeyboard
from esphome.const import CONF_ID, ENTITY_CATEGORY_DIAGNOSTIC

DEPENDENCIES = ["esp32", "ble_keyboard"]
AUTO_LOAD = ["sensor"]
CONFLICTS_WITH = ["esp32_ble"]

remote_ns = cg.esphome_ns.namespace("ble_keyboard_remote")
Remote = remote_ns.class_("Remote", cg.Component)
COUNTER = sensor.sensor_schema(accuracy_decimals=0, entity_category=ENTITY_CATEGORY_DIAGNOSTIC)

CONFIG_SCHEMA = cv.COMPONENT_SCHEMA.extend({
    cv.GenerateID(): cv.declare_id(Remote),
    cv.Required("keyboard_id"): cv.use_id(BleKeyboard),
    cv.Required("wake_window"): cv.use_id(number.Number),
    cv.Optional("bench"): cv.Schema({
        cv.Required("keys_sent"): COUNTER,
        cv.Required("keys_not_sent"): COUNTER,
    }),
})


async def to_code(config):
    keyboard = await cg.get_variable(config["keyboard_id"])
    window = await cg.get_variable(config["wake_window"])
    var = cg.new_Pvariable(config[CONF_ID], keyboard, window)
    await cg.register_component(var, config)
    # HomeOps v0.8.0 has neither manual advertising nor a report result callback.
    for symbol in ("esp_ble_gap_start_advertising", "esp_ble_gap_stop_advertising"):
        cg.add_build_flag(f"-Wl,--wrap={symbol}")
    if "bench" in config:
        cg.add_define("USE_BLE_KEYBOARD_REMOTE_BENCH")
        cg.add_build_flag("-Wl,--wrap=esp_ble_gatts_send_indicate")
        sent = await sensor.new_sensor(config["bench"]["keys_sent"])
        missed = await sensor.new_sensor(config["bench"]["keys_not_sent"])
        cg.add(var.set_counters(sent, missed))
