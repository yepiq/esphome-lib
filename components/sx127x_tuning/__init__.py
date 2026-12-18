"""Use the native SX127x tuning platforms when available in the builder."""

from esphome.const import CONF_PLATFORM
from esphome.core import CORE


def native_platform(domain, platform):
    """Hand the validated entry to ESPHome's own source collector and code generator."""

    def select(config):
        # A platform's schema is called without the platform key. ESPHome restores
        # it before final validation, then iter_components() uses it to find C++ files.
        config[CONF_PLATFORM] = platform
        CORE.loaded_platforms.add(f"{domain}/{platform}")

    return select
