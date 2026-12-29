"""GC2145 with exclusive raw sampling and JPEG capture on a classic ESP32."""

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import pins
from esphome.components import binary_sensor, i2c, number, switch
from esphome.components.esp32 import add_idf_component, add_idf_sdkconfig_option
from esphome.const import CONF_ID
from esphome.core.entity_helpers import setup_entity

AUTO_LOAD = ["binary_sensor", "camera", "number", "switch", "json"]
DEPENDENCIES = ["esp32", "i2c", "psram"]
CONFLICTS_WITH = ["esp32_camera"]

ns = cg.esphome_ns.namespace("gc2145_camera")
Camera = ns.class_("GC2145Camera", cg.Component, cg.EntityBase)
AutoSwitch = ns.class_("AutoSwitch", switch.Switch)
RegisterNumber = ns.class_("RegisterNumber", number.Number)

# Order matches Control in controls.h.
SWITCHES = ("auto_exposure", "auto_gain", "auto_white_balance")
NUMBERS = {"exposure": 8191, "gain": 255, "red_gain": 255, "blue_gain": 255}
SYNC_PINS = ("vsync_pin", "href_pin", "pixel_clock_pin")


def entity(key, **extra):
    return cv.Optional(
        key,
        default={"name": key.replace("_", " ").title(), "entity_category": "config", **extra},
    )


CONFIG_SCHEMA = cv.ENTITY_BASE_SCHEMA.extend({
    cv.GenerateID(): cv.declare_id(Camera),
    cv.Required("i2c_id"): cv.use_id(i2c.InternalI2CBus),
    cv.Required("data_pins"): cv.All([pins.internal_gpio_input_pin_number], cv.Length(min=8, max=8)),
    **{cv.Required(pin): pins.internal_gpio_input_pin_number for pin in SYNC_PINS},
    cv.Required("power_down_pin"): pins.internal_gpio_output_pin_number,
    cv.Required("clock_pin"): pins.internal_gpio_output_pin_number,
    cv.Optional("bench"): cv.Schema({
        entity("settled", entity_category="diagnostic"): binary_sensor.binary_sensor_schema(),
    }),
    **{entity(key): switch.switch_schema(
        AutoSwitch, block_inverted=True, default_restore_mode="DISABLED"
    ) for key in SWITCHES},
    **{entity(key, mode="box"): number.number_schema(RegisterNumber) for key in NUMBERS},
}).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    cg.add_define("USE_CAMERA")
    var = cg.new_Pvariable(config[CONF_ID])
    await setup_entity(var, config, "camera")
    await cg.register_component(var, config)
    if "bench" in config:
        cg.add_define("USE_GC2145_CAMERA_BENCH")
        cg.add(var.set_settled(await binary_sensor.new_binary_sensor(config["bench"]["settled"])))
    bus = await cg.get_variable(config["i2c_id"])
    cg.add(
        var.set_pins(
            bus, config["clock_pin"], config["power_down_pin"],
            config["data_pins"], *(config[k] for k in SYNC_PINS),
        )
    )
    for index, key in enumerate(SWITCHES):
        await switch.new_switch(config[key], var, index)
    for index, (key, high) in enumerate(NUMBERS.items()):
        await number.new_number(config[key], var, index, min_value=0, max_value=high, step=1)
    # Match the ESPHome camera driver and keep DMA processing off the Wi-Fi core.
    add_idf_component(name="espressif/esp32-camera", ref="2.1.7")
    add_idf_sdkconfig_option("CONFIG_SCCB_HARDWARE_I2C_DRIVER_NEW", True)
    add_idf_sdkconfig_option("CONFIG_SCCB_HARDWARE_I2C_DRIVER_LEGACY", False)
    add_idf_sdkconfig_option("CONFIG_CAMERA_CORE0", False)
    add_idf_sdkconfig_option("CONFIG_CAMERA_CORE1", True)
