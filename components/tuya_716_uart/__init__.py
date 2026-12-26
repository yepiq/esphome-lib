import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import tuya, uart
from esphome.const import CONF_ID, CONF_UART_ID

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


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await uart.register_uart_device(var, config)
    hub = await cg.get_variable(config[tuya.CONF_TUYA_ID])
    cg.add(var.set_tuya_parent(hub))
