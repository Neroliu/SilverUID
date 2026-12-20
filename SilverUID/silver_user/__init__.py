from __future__ import annotations

import re
import asyncio

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.prefix import silver_prefix
from ..utils.database.models import SilverBind, validate_silver_uid

sv_silver_user = SV("silver账号绑定")


def _extract_uid_arg(raw_text: str) -> str:
    text = raw_text.strip()
    if not text:
        return ""
    # 兼容 `by绑定 uid 1000000001` / `by绑定1000000001` / `by绑定：1000000001`
    cleaned = re.sub(r"^(?:uid|UID|：|:|\s)+", "", text).strip()
    return cleaned.split()[0] if cleaned else ""


def _read_gacha_total_hint(uid: str) -> str:
    from ..silver_gacha.gacha_store import get_gacha_summary_counts

    total, five_star = get_gacha_summary_counts(uid)
    if total > 0:
        return f"（已存抽卡 {total} 抽 / 5★ {five_star} 个）"
    return ""


@sv_silver_user.on_command(("绑定", "绑定uid", "绑定UID"), block=True)
async def bind_silver_uid(bot: Bot, ev: Event) -> None:
    p = silver_prefix()
    raw_arg = _extract_uid_arg(ev.text)
    if not raw_arg:
        await bot.send(
            f"[白银之城] 请附带游戏 UID，例如：{p}绑定 1000000001\n"
            f"绑定后即可使用 {p}抽卡帮助 获取一键导卡命令。"
        )
        return

    ok, uid_or_err = validate_silver_uid(raw_arg)
    if not ok:
        await bot.send(f"[白银之城] 绑定失败：{uid_or_err}\n示例：{p}绑定 1000000001")
        return

    uid = uid_or_err
    code = await SilverBind.insert_uid(
        ev.user_id,
        ev.bot_id,
        uid,
        ev.group_id,
        is_digit=True,
    )
    if code == -2:
        # 已绑定该 UID 时顺便切换为当前活跃 UID
        await SilverBind.switch_uid_by_game(ev.user_id, ev.bot_id, uid)
        await bot.send(
            f"[白银之城] UID [{uid}] 已在你的绑定列表中，已为你切换为当前活跃 UID。"
        )
        return
    if code != 0:
        await bot.send(f"[白银之城] 绑定 UID [{uid}] 失败（错误码 {code}），请稍后重试。")
        return

    # 多 UID 场景将新绑定的 UID 切为当前活跃 UID，符合玩家直觉
    uid_list = await SilverBind.get_uid_list_by_game(ev.user_id, ev.bot_id) or []
    if len(uid_list) > 1 and uid_list[0] != uid:
        await SilverBind.switch_uid_by_game(ev.user_id, ev.bot_id, uid)

    await bot.send(
        f"[白银之城] 成功绑定 UID [{uid}] 并设为当前账号 ✅\n"
        f"• 发送 {p}抽卡帮助 获取一键抓包上传命令\n"
        f"• 发送 {p}查看 可查看已绑定的全部 UID"
    )


@sv_silver_user.on_fullmatch(
    ("查看", "查看uid", "查看UID", "我的uid", "我的UID", "uid", "UID"),
    block=True,
)
async def view_silver_uids(bot: Bot, ev: Event) -> None:
    p = silver_prefix()
    uid_list = await SilverBind.get_uid_list_by_game(ev.user_id, ev.bot_id)
    if not uid_list:
        await bot.send(
            f"[白银之城] 你还没有绑定游戏 UID。\n"
            f"请先发送：{p}绑定 <游戏UID>（例如：{p}绑定 1000000001）"
        )
        return

    lines = ["[白银之城] 当前已绑定的 UID 列表："]
    for idx, uid in enumerate(uid_list, start=1):
        tag = " [当前]" if idx == 1 else ""
        hint = await asyncio.to_thread(_read_gacha_total_hint, uid)
        lines.append(f"{idx}. {uid}{tag}{hint}")
    lines.append(f"\n• 切换账号：{p}切换 [UID]")
    lines.append(f"• 解绑账号：{p}解绑 <UID>")
    await bot.send("\n".join(lines))


@sv_silver_user.on_command(("切换", "切换uid", "切换UID"), block=True)
async def switch_silver_uid(bot: Bot, ev: Event) -> None:
    p = silver_prefix()
    target = _extract_uid_arg(ev.text)
    if target and not target.isdigit():
        await bot.send(f"[白银之城] 请输入有效的纯数字 UID，例如：{p}切换 1000000001")
        return

    code = await SilverBind.switch_uid_by_game(
        ev.user_id,
        ev.bot_id,
        target or None,
    )
    if code == -1:
        await bot.send(f"[白银之城] 你还没有绑定任何 UID，请先发送 {p}绑定 <游戏UID>")
        return
    if code == -2:
        await bot.send(
            f"[白银之城] UID [{target}] 不在你的绑定列表中，可先发送 {p}查看 确认。"
        )
        return
    if code == -3:
        cur = await SilverBind.get_uid_by_game(ev.user_id, ev.bot_id)
        await bot.send(f"[白银之城] 你当前仅绑定了 1 个 UID [{cur}]，无需切换。")
        return

    active = await SilverBind.get_uid_by_game(ev.user_id, ev.bot_id)
    await bot.send(f"[白银之城] 已切换当前活跃 UID 为 [{active}] ✅")


@sv_silver_user.on_command(("解绑", "解绑uid", "解绑UID", "删除uid", "删除UID"), block=True)
async def unbind_silver_uid(bot: Bot, ev: Event) -> None:
    p = silver_prefix()
    uid_list = await SilverBind.get_uid_list_by_game(ev.user_id, ev.bot_id)
    if not uid_list:
        await bot.send("[白银之城] 你当前没有绑定任何 UID。")
        return

    target = _extract_uid_arg(ev.text)
    if not target:
        if len(uid_list) == 1:
            target = uid_list[0]
        else:
            await bot.send(
                f"[白银之城] 你绑定了多个 UID，请指定要解绑的 UID：\n"
                f"当前列表：{', '.join(uid_list)}\n"
                f"示例：{p}解绑 {uid_list[0]}"
            )
            return

    code = await SilverBind.delete_uid(ev.user_id, ev.bot_id, target)
    if code != 0:
        await bot.send(
            f"[白银之城] 解绑失败：UID [{target}] 不在你的绑定列表中。\n"
            f"请发送 {p}查看 确认当前已绑定的 UID。"
        )
        return

    remaining = await SilverBind.get_uid_list_by_game(ev.user_id, ev.bot_id) or []
    if remaining:
        await bot.send(
            f"[白银之城] 已解绑 UID [{target}] ✅\n"
            f"当前活跃 UID 已自动切为 [{remaining[0]}]。"
        )
    else:
        await bot.send(
            f"[白银之城] 已解绑 UID [{target}] ✅\n"
            f"本地已保存的抽卡记录文件不会被自动删除；后续重新 {p}绑定 {target} 即可继续查看。"
        )
