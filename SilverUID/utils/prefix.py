from __future__ import annotations

from gsuid_core.sv import get_plugin_available_prefix


def silver_prefix() -> str:
    return get_plugin_available_prefix("SilverUID")
