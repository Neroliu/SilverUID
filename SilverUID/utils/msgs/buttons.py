from __future__ import annotations

from typing import Literal

from gsuid_core.message_models import Button

from ..prefix import silver_prefix

ButtonRows = list[list[Button]]


def cmd_btn(text: str, cmd: str, *, style: Literal[0, 1] = 1) -> Button:
    return Button(text, f"{silver_prefix()}{cmd}", action=2, style=style)


def link_btn(text: str, url: str) -> Button:
    return Button(text, url, action=0)


def help_buttons() -> ButtonRows:
    return [
        [cmd_btn("官方公告", "公告"), cmd_btn("攻略提供方", "攻略提供方")],
        [cmd_btn("强度榜", "强度榜"), cmd_btn("厄什栗攻略", "厄什栗攻略")],
    ]


def guide_buttons(name: str, *, is_char: bool = True) -> ButtonRows:
    if is_char:
        return [[cmd_btn("查看别名", f"{name}别名"), cmd_btn("攻略提供方", "攻略提供方")]]
    return [[cmd_btn("攻略提供方", "攻略提供方")]]


def notice_list_buttons(sample_ids: list[int]) -> ButtonRows:
    row = [cmd_btn(f"公告 #{nid}", f"公告 {nid}") for nid in sample_ids[:3]]
    return [row] if row else []


def notice_detail_buttons(url: str) -> ButtonRows:
    return [[link_btn("查看官网原文", url), cmd_btn("返回公告列表", "公告")]]
