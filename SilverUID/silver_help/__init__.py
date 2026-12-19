from __future__ import annotations

from PIL import Image

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event
from gsuid_core.help.utils import register_help

from .get_help import get_help
from ..utils.msgs.buttons import help_buttons
from ..silver_config.prefix import silver_prefix
from ..utils.resource.RESOURCE_PATH import ICON_PATH

sv_silver_help = SV("silver帮助")


@sv_silver_help.on_fullmatch("帮助", block=True)
async def send_silver_help(bot: Bot, ev: Event) -> None:
    await bot.send_option(await get_help(ev.user_pm), help_buttons())


register_help("SilverUID", f"{silver_prefix()}帮助", Image.open(ICON_PATH))
