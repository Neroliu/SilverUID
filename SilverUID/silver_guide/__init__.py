from __future__ import annotations

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from .guide import get_guide, get_guide_overview
from ..utils.constants import COMMAND_NAME_PATTERN

sv_silver_guide = SV("silver攻略", priority=10)


@sv_silver_guide.on_fullmatch(("攻略提供方", "攻略列表", "攻略作者"), block=True)
async def silver_guide_providers_cmd(bot: Bot, ev: Event) -> None:
    await get_guide_overview(bot, ev)


@sv_silver_guide.on_fullmatch(
    ("强度榜", "节奏榜", "排行", "排行榜", "dps榜", "DPS榜", "开荒攻略", "新手攻略", "配队榜", "配队推荐"),
    block=True,
    to_ai="""查询《白银之城》通用专题攻略图（强度榜/节奏榜/开荒攻略/配队榜）。

当用户问「白银之城强度榜 / 节奏榜 / 开荒怎么玩 / 推荐配队」时调用。
Args:
    text: 例如 "强度榜"、"节奏榜"、"开荒攻略"、"配队榜"。
""",
)
async def silver_special_guide_cmd(bot: Bot, ev: Event) -> None:
    await get_guide(bot, ev, ev.raw_text)


@sv_silver_guide.on_regex(
    rf"^(?P<char_name>{COMMAND_NAME_PATTERN})(?:攻略|gl)$",
    block=True,
    to_ai="""查询《白银之城》角色攻略一图流（叫我棉被、梦轩dada 等社区作者贡献的配装、养成与配队攻略）。

当用户问「<角色>攻略 / <角色>怎么养 / <角色>配队 / <角色>行装推荐」时调用。
text 必须是 "<角色名>攻略" 或 "<角色名>gl" 格式。例: "厄什栗攻略"、"灰姑娘攻略"、"侦探gl"。

Args:
    text: "<角色名>攻略" 或 "<角色名>gl"。
""",
)
async def silver_guide_cmd(bot: Bot, ev: Event) -> None:
    char_name = ev.regex_dict["char_name"]
    if "排除" in char_name:
        return
    await get_guide(bot, ev, char_name)
