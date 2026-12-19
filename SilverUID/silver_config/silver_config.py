from __future__ import annotations

from gsuid_core.utils.plugins_config.gs_config import StringConfig

from .config_default import CONFIG_DEFAULT
from ..utils.resource.RESOURCE_PATH import CONFIG_PATH

SilverConfig = StringConfig(
    "SilverUID",
    CONFIG_PATH,
    CONFIG_DEFAULT,
)
