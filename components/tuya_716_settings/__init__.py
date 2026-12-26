"""Model 716 packed schedule and backlight settings."""

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import datetime, number, switch, tuya, uart
from esphome.const import CONF_ID, CONF_UART_ID

DEPENDENCIES = ["tuya", "uart"]
AUTO_LOAD = ["datetime", "number", "switch"]

ns = cg.esphome_ns.namespace("tuya_716_settings")
Settings = ns.class_("Settings", cg.Component)
SettingTime = ns.class_("SettingTime", datetime.TimeEntity)
SettingNumber = ns.class_("SettingNumber", number.Number)
NightMode = ns.class_("NightMode", switch.Switch)

EVENTS = [f"workday_{i}" for i in range(1, 7)] + ["weekend_1", "weekend_2"]
TIMES = [f"{event}_time" for event in EVENTS] + ["night_mode_start", "night_mode_end"]
# The 716 manual specifies 5–95 °C. The MCU's configured limits constrain writes further.
NUMBERS = {
    **{f"{event}_temperature": ("°C", "temperature", 5, 95, 0.5) for event in EVENTS},
    "night_mode_delay": ("s", "duration", 0, 65535, 1),
    "backlight_brightness": ("%", None, 1, 100, 1),
}


def entity(key, **extra):
    return cv.Optional(
        key,
        default={
            "id": f"thermostat_{key}",
            "name": key.replace("_", " ").title(),
            "entity_category": "config",
            "disabled_by_default": key.startswith(("workday_", "weekend_")),
            **extra,
        },
    )


CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(Settings),
        cv.Required(tuya.CONF_TUYA_ID): cv.use_id(tuya.Tuya),
        cv.Required(CONF_UART_ID): cv.use_id(uart.UARTComponent),
        **{entity(key): datetime.time_schema(SettingTime) for key in TIMES},
        **{
            entity(key, mode="box"): number.number_schema(
                SettingNumber,
                unit_of_measurement=unit,
                device_class=device_class or cv.UNDEFINED,
            )
            for key, (unit, device_class, *_) in NUMBERS.items()
        },
        entity("night_mode"): switch.switch_schema(
            NightMode, block_inverted=True, default_restore_mode="DISABLED"
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    hub = await cg.get_variable(config[tuya.CONF_TUYA_ID])
    bus = await cg.get_variable(config[CONF_UART_ID])
    cg.add(var.set_parents(hub, bus))
    for index, key in enumerate(TIMES):
        await datetime.new_datetime(config[key], var, index)
    for index, (key, (_, _, low, high, step)) in enumerate(NUMBERS.items()):
        await number.new_number(
            config[key], var, index, min_value=low, max_value=high, step=step
        )
    await switch.new_switch(config["night_mode"], var)
