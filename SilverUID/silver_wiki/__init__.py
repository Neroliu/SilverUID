from __future__ import annotations

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from .draw_wiki import (
    draw_motive_card,
    draw_char_list_card,
    draw_char_skills_card,
    draw_motive_list_card,
    draw_char_persona_card,
    draw_char_overview_card,
)
from .wiki_store import WIKI_STORE
from ..utils.prefix import silver_prefix

sv_silver_wiki_list = SV("silver图鉴列表", priority=5)
sv_silver_wiki = SV("silver图鉴", priority=8)

_SKILL_SUFFIXES = ("技能", "天赋", "天賦", "jn", "JN")
_PERSONA_SUFFIXES = ("命座", "命坐", "人格", "共鸣链", "共鳴鏈", "mz", "MZ", "gml", "GML")
_MOTIVE_ONLY_SUFFIXES = ("动机图鉴", "武器图鉴", "动机", "武器")
_CHAR_ONLY_SUFFIXES = ("角色图鉴",)
_GENERAL_SUFFIXES = ("图鉴", "圖鑑", "wiki", "Wiki", "WIKI", "介绍", "介紹")

_ALL_SUFFIXES = "|".join(
    sorted(
        (*_SKILL_SUFFIXES, *_PERSONA_SUFFIXES, *_MOTIVE_ONLY_SUFFIXES, *_CHAR_ONLY_SUFFIXES, *_GENERAL_SUFFIXES),
        key=len,
        reverse=True,
    )
)


def _wiki_not_ready_msg() -> str:
    p = silver_prefix()
    return (
        f"[白银之城] 本地尚未同步图鉴数据。\n"
        f"请管理员发送 {p}下载全部资源 同步 SilverMeta 资源仓后再试。"
    )


@sv_silver_wiki_list.on_fullmatch(
    ("角色列表", "角色图鉴", "图鉴列表", "全角色列表", "角色一览"),
    block=True,
    to_ai="查看《白银之城》全部已收录角色的图鉴总览列表图。",
)
async def send_char_list(bot: Bot, ev: Event) -> str | None:
    _ = ev
    chars = WIKI_STORE.list_characters()
    if not chars:
        await bot.send(_wiki_not_ready_msg())
        return None
    img = await draw_char_list_card(chars)
    await bot.send(img)
    return f"已发送《白银之城》角色图鉴列表，共 {len(chars)} 名角色。"


@sv_silver_wiki_list.on_fullmatch(
    ("动机列表", "武器列表", "动机图鉴", "武器图鉴", "全动机列表", "动机一览"),
    block=True,
    to_ai="查看《白银之城》全部已收录动机（武器）的图鉴总览列表图。",
)
async def send_motive_list(bot: Bot, ev: Event) -> str | None:
    _ = ev
    motives = WIKI_STORE.list_motives()
    if not motives:
        await bot.send(_wiki_not_ready_msg())
        return None
    img = await draw_motive_list_card(motives)
    await bot.send(img)
    return f"已发送《白银之城》动机图鉴列表，共 {len(motives)} 把动机。"


@sv_silver_wiki.on_regex(
    rf"^(?P<name>[\u4e00-\u9fa5a-zA-Z0-9·\-\s]{{1,24}}?)\s*(?P<kind>{_ALL_SUFFIXES})$",
    block=True,
    to_ai=(
        "查询《白银之城》角色或动机（武器）的图鉴卡片。\n"
        "- '<角色名>图鉴' / '<角色名>wiki' / '<角色名>介绍': 角色总览图鉴\n"
        "- '<角色名>技能' / '<角色名>天赋': 角色完整技能说明\n"
        "- '<角色名>命座' / '<角色名>人格': 角色 6 阶人格（命座）详情\n"
        "- '<动机名>图鉴' / '<动机名>介绍': 动机属性、精炼特效与故事"
    ),
)
async def send_silver_wiki(bot: Bot, ev: Event) -> str | None:
    raw_name = (ev.regex_dict.get("name") or "").strip()
    kind = (ev.regex_dict.get("kind") or "").strip()
    if not raw_name:
        return None

    if not WIKI_STORE.is_ready:
        await bot.send(_wiki_not_ready_msg())
        return None

    p = silver_prefix()

    # 1. 技能详情
    if kind in _SKILL_SUFFIXES:
        char = WIKI_STORE.find_character(raw_name)
        if char is None:
            sug = WIKI_STORE.suggest_characters(raw_name)
            tip = f"\n你是不是想找：{'、'.join(sug)}" if sug else f"\n可发送 {p}角色列表 查看全部角色。"
            await bot.send(f"[白银之城] 未找到角色「{raw_name}」的技能图鉴。{tip}")
            return None
        img = await draw_char_skills_card(char)
        await bot.send(img)
        return f"已发送角色「{char.name}」的技能详情图（共 {len(char.skills)} 个技能）。"

    # 2. 命座 / 人格详情
    if kind in _PERSONA_SUFFIXES:
        char = WIKI_STORE.find_character(raw_name)
        if char is None:
            sug = WIKI_STORE.suggest_characters(raw_name)
            tip = f"\n你是不是想找：{'、'.join(sug)}" if sug else f"\n可发送 {p}角色列表 查看全部角色。"
            await bot.send(f"[白银之城] 未找到角色「{raw_name}」的人格/命座图鉴。{tip}")
            return None
        img = await draw_char_persona_card(char)
        await bot.send(img)
        return f"已发送角色「{char.name}」的 6 阶人格/命座详情图。"

    # 3. 明确查动机/武器
    if kind in _MOTIVE_ONLY_SUFFIXES:
        motive = WIKI_STORE.find_motive(raw_name)
        if motive is None:
            sug = WIKI_STORE.suggest_motives(raw_name)
            tip = f"\n你是不是想找：{'、'.join(sug)}" if sug else f"\n可发送 {p}动机列表 查看全部动机。"
            await bot.send(f"[白银之城] 未找到动机「{raw_name}」。{tip}")
            return None
        img = await draw_motive_card(motive)
        await bot.send(img)
        return f"已发送 {motive.rarity}★ 动机「{motive.name}」图鉴卡片。"

    # 4. 明确查角色图鉴
    if kind in _CHAR_ONLY_SUFFIXES:
        char = WIKI_STORE.find_character(raw_name)
        if char is None:
            sug = WIKI_STORE.suggest_characters(raw_name)
            tip = f"\n你是不是想找：{'、'.join(sug)}" if sug else f"\n可发送 {p}角色列表 查看全部角色。"
            await bot.send(f"[白银之城] 未找到角色「{raw_name}」的图鉴。{tip}")
            return None
        img = await draw_char_overview_card(char)
        await bot.send(img)
        return f"已发送 {char.rarity}★ 角色「{char.name}」（{char.element}/{char.identity}）总览图鉴。"

    # 5. 通用后缀（图鉴 / wiki / 介绍）：优先命中角色，再命中动机
    char = WIKI_STORE.find_character(raw_name)
    if char is not None:
        img = await draw_char_overview_card(char)
        await bot.send(img)
        return f"已发送 {char.rarity}★ 角色「{char.name}」（{char.element}/{char.identity}）总览图鉴。"

    motive = WIKI_STORE.find_motive(raw_name)
    if motive is not None:
        img = await draw_motive_card(motive)
        await bot.send(img)
        return f"已发送 {motive.rarity}★ 动机「{motive.name}」图鉴卡片。"

    sug = WIKI_STORE.suggest_any(raw_name)
    tip = (
        f"\n你是不是想找：{'、'.join(sug)}"
        if sug
        else f"\n可发送 {p}角色列表 或 {p}动机列表 查看全部条目。"
    )
    await bot.send(f"[白银之城] 未找到「{raw_name}」对应的角色或动机图鉴。{tip}")
    return None
