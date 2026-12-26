import esphome.codegen as cg
import esphome.config_validation as cv
import esphome.final_validate as fv
from esphome.components import tuya, uart
from esphome.const import CONF_ID, CONF_TIME_ID, CONF_UART_ID
from esphome.core import CORE

DEPENDENCIES = ["tuya", "uart"]

ThermostatUART = cg.esphome_ns.namespace("tuya_716_uart").class_(
    "ThermostatUART", uart.UARTComponent
)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(ThermostatUART),
        cv.Required(CONF_UART_ID): cv.use_id(uart.UARTComponent),
        cv.Required(tuya.CONF_TUYA_ID): cv.use_id(tuya.Tuya),
    }
)


def FINAL_VALIDATE_SCHEMA(config):
    # R9Lite can start at noon without requesting local time. ESPHome 2026.11+
    # can push it every minute. Keep an explicit dashboard choice intact.
    if not hasattr(tuya, "CONF_FORCE_TIME_SYNC"):
        return
    hub = fv.get_declaring_config(config[tuya.CONF_TUYA_ID])
    if CONF_TIME_ID in hub and tuya.CONF_FORCE_TIME_SYNC not in CORE.raw_config["tuya"]:
        hub[tuya.CONF_FORCE_TIME_SYNC] = True


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await uart.register_uart_device(var, config)
    hub = await cg.get_variable(config[tuya.CONF_TUYA_ID])
    cg.add(var.set_tuya_parent(hub))
