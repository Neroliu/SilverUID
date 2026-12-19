from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from gsuid_core.help.model import PluginHelp
from gsuid_core.help.draw_new_plugin_help import get_new_help

from ..version import SilverUID_version
from ..silver_config.prefix import silver_prefix
from ..utils.resource.RESOURCE_PATH import ICON_PATH

HELP_DATA = Path(__file__).resolve().parent / "help.json"


def get_help_data() -> dict[str, PluginHelp]:
    return json.loads(HELP_DATA.read_text(encoding="utf-8"))


plugin_help = get_help_data()


async def get_help(pm: int) -> bytes | str:
    return await get_new_help(
        plugin_name="SilverUID",
        plugin_info={f"v{SilverUID_version}": ""},
        plugin_icon=Image.open(ICON_PATH),
        plugin_help=plugin_help,
        plugin_prefix=silver_prefix(),
        help_mode="dark",
        banner_sub_text="白银之城 · Silver Palace",
        enable_cache=False,
        column=3,
        pm=pm,
    )
