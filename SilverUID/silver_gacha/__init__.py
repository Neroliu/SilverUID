from __future__ import annotations

import base64
import asyncio
import ipaddress
from urllib.parse import urlparse

import httpx

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment

from .gacha_model import (
    get_region_label,
    parse_gacha_import_bytes,
    resolve_pool_id_from_query,
    looks_like_silver_gacha_json,
)
from .gacha_store import (
    load_gacha_data,
    delete_gacha_data,
    export_gacha_bytes,
    import_gacha_payload,
)
from .merge_utils import sort_pool_ids, compute_pool_stats
from ..utils.prefix import silver_prefix
from .upload_router import (
    MAX_UPLOAD_BYTES,
    resolve_server_url,
    get_upload_ttl_seconds,
    build_powershell_oneliner,
    issue_upload_session_for_event,
)
from .draw_gachalogs import draw_gacha_card
from ..utils.constants import SILVER_HTTP_USER_AGENT
from ..utils.database.models import SilverBind
from ..silver_config.silver_config import SilverConfig

sv_silver_gacha = SV("silver抽卡记录")
sv_silver_gacha_file = SV("silver抽卡文件导入", area="ALL")


async def _require_bound_uid(bot: Bot, ev: Event) -> str | None:
    uid = await SilverBind.get_uid_by_game(ev.user_id, ev.bot_id)
    if not uid:
        p = silver_prefix()
        await bot.send(
            f"[白银之城] 请先绑定游戏 UID 后再使用抽卡功能。\n"
            f"绑定示例：{p}绑定 1000000001"
        )
        return None
    return uid


def _is_blocked_ssrf_host(hostname: str | None) -> bool:
    """拦截云元数据地址与链路本地地址，防止通过文件下载 URL 触发 SSRF。"""
    if not hostname:
        return True
    host = hostname.strip().lower().rstrip(".")
    if host in ("metadata.google.internal", "metadata"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return True
    except ValueError:
        pass
    return False


async def _read_event_file_bytes(ev: Event) -> bytes | None:
    if not ev.file:
        return None
    if ev.file_type == "base64":
        try:
            raw = base64.b64decode(ev.file)
            return raw if len(raw) <= MAX_UPLOAD_BYTES else None
        except Exception as exc:
            logger.debug(f"[SilverUID·抽卡] base64 文件解码失败: {exc}")
            return None

    if ev.file_type == "url":
        parsed = urlparse(ev.file)
        if parsed.scheme not in ("http", "https") or _is_blocked_ssrf_host(parsed.hostname):
            return None
        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=False,
                headers={"User-Agent": SILVER_HTTP_USER_AGENT},
            ) as client:
                async with client.stream("GET", ev.file) as resp:
                    resp.raise_for_status()
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in resp.aiter_bytes(65536):
                        total += len(chunk)
                        if total > MAX_UPLOAD_BYTES:
                            return None
                        chunks.append(chunk)
                    return b"".join(chunks)
        except Exception as exc:
            logger.warning(f"[SilverUID·抽卡] 下载用户上传的 JSON 文件失败: {exc}")
            return None

    return None


@sv_silver_gacha.on_fullmatch(
    ("抽卡帮助", "抽卡导入帮助", "破幕帮助", "导卡帮助", "获取抽卡记录"),
    block=True,
)
async def send_gacha_help(bot: Bot, ev: Event) -> None:
    uid = await _require_bound_uid(bot, ev)
    if not uid:
        return

    p = silver_prefix()
    server_url = resolve_server_url()
    allow_group_token = bool(SilverConfig.get_config("SilverGachaAllowGroupToken").data)

    if server_url is None:
        await bot.send(
            f"[白银之城] 当前绑定 UID：[{uid}]\n"
            f"管理员尚未在后台配置【抽卡服务域名（SilverServerUrl）】，暂未开启一键自动回传。\n\n"
            f"• 管理员可在 GsCore WebConsole -> 配置管理 -> SilverUID配置 中填写公网/反代域名（参考 XW 登录域名）。\n"
            f"• 离线兜底导入：如已拿到抓包导出的 `silver_gacha_{uid}.json` 或单池 `pool_*.json`，"
            f"可直接将该 JSON 文件发送给 Bot（私聊或群聊均可）自动导入！"
        )
        return

    if ev.group_id and not allow_group_token:
        await bot.send(
            f"[白银之城] 当前绑定 UID：[{uid}]\n"
            f"为防止群内他人误用你的一次性上传凭证，请【私聊 Bot】发送 `{p}抽卡帮助` 获取专属一键 PowerShell 命令。\n"
            f"（若已在本地导出 `silver_gacha_{uid}.json`，也可直接发送到本群或私聊自动导入。）",
            at_sender=True,
        )
        return

    session = await issue_upload_session_for_event(ev, uid)
    ttl_min = max(1, get_upload_ttl_seconds() // 60)
    cmd = build_powershell_oneliner(server_url, session.token, uid)

    guide_msg = (
        f"[白银之城] 抽卡记录一键抓取与自动上传（当前 UID：{uid}）\n"
        f"1. 在 Windows 电脑打开「PowerShell」窗口（无需安装 Python 或其他工具）。\n"
        f"2. 复制下一条命令粘贴回车运行；如弹窗询问信任临时证书请点「是」。\n"
        f"3. 打开《白银之城》游戏 → 进入【破幕】→【查看记录】，依次点击各卡池让记录加载。\n"
        f"4. 回到 PowerShell 按【回车 Enter】，脚本会自动拉取并上传到本 Bot，完成后自动还原系统代理并清理临时证书。\n"
        f"• 凭证有效期：{ttl_min} 分钟（一次性有效，仅限 UID {uid}）。\n"
        f"• 若上传失败会自动保存 JSON 到桌面，直接发给 Bot（私聊或群聊均可）即可兜底导入。"
    )
    await bot.send(guide_msg)
    await bot.send(cmd)


@sv_silver_gacha.on_fullmatch(("导入抽卡", "抽卡导入", "导入抽卡记录", "导入破幕记录"), block=True)
async def send_gacha_import_tip(bot: Bot, ev: Event) -> None:
    uid = await _require_bound_uid(bot, ev)
    if not uid:
        return
    p = silver_prefix()
    await bot.send(
        f"[白银之城] 当前绑定 UID：[{uid}]\n"
        f"支持两种导入方式：\n"
        f"1. 一键自动抓取上传：发送 {p}抽卡帮助 获取 PowerShell 一键命令。\n"
        f"2. JSON 文件兜底导入：直接将导出的 `silver_gacha_{uid}.json`（或单池 `pool_*.json`）"
        f"发送到私聊或群聊即可自动识别并合并入库。"
    )


@sv_silver_gacha_file.on_file("json", prefix=False, block=False)
async def handle_gacha_json_file(bot: Bot, ev: Event) -> None:
    raw_bytes = await _read_event_file_bytes(ev)
    if not raw_bytes:
        return

    # 群聊和私聊均放行，但对非白银之城抽卡 JSON 静默忽略，避免误打扰群聊日常传文件
    if not looks_like_silver_gacha_json(raw_bytes):
        return

    uid = await _require_bound_uid(bot, ev)
    if not uid:
        return

    try:
        payload = parse_gacha_import_bytes(raw_bytes)
        summary = await asyncio.to_thread(
            import_gacha_payload,
            uid,
            payload,
            require_uid_match=True,
        )
    except ValueError as exc:
        await bot.send(f"[白银之城] 抽卡文件导入失败：{exc}", at_sender=bool(ev.group_id))
        return
    except Exception as exc:
        logger.exception(f"[SilverUID·抽卡] 文件导入异常: {exc}")
        await bot.send("[白银之城] 抽卡文件解析失败，请确认文件完整未损坏。", at_sender=bool(ev.group_id))
        return

    await bot.send(f"[白银之城] {summary.format_message()}", at_sender=bool(ev.group_id))

    if bool(SilverConfig.get_config("SilverGachaAutoSendCard").data) and summary.total_records > 0:
        try:
            img = await draw_gacha_card(summary.stored)
            await bot.send(img)
        except Exception as exc:
            logger.warning(f"[SilverUID·抽卡] 导入后渲染抽卡图失败: {exc}")


@sv_silver_gacha.on_command(
    ("抽卡记录", "破幕记录", "抽卡分析", "抽卡查询", "破幕分析"),
    block=True,
    to_ai="查询用户绑定的《白银之城》抽卡（破幕）记录统计与 5★ 出货分析卡片，可选附带卡池名称筛选（如限时剧目、限时独白、固定剧目）。",
)
async def query_gacha_records(bot: Bot, ev: Event) -> str | None:
    uid = await _require_bound_uid(bot, ev)
    if not uid:
        return None

    p = silver_prefix()
    data = await asyncio.to_thread(load_gacha_data, uid)
    if data is None or not any(data.pools.values()):
        await bot.send(
            f"[白银之城] UID [{uid}] 暂无已保存的抽卡记录。\n"
            f"请先发送 {p}抽卡帮助 获取一键抓包上传命令，或直接发送抽卡 JSON 文件导入。"
        )
        return None

    arg = ev.text.strip()
    pool_filter: str | None = None
    if arg:
        pool_filter = resolve_pool_id_from_query(arg)
        if pool_filter is None:
            await bot.send(
                f"[白银之城] 未识别的卡池名称「{arg}」。\n"
                f"可选卡池：限时剧目、限时独白、固定剧目（留空查看全部卡池）。"
            )
            return None
        if not data.pools.get(pool_filter):
            await bot.send(f"[白银之城] UID [{uid}] 在卡池「{arg}」中暂无抽卡记录。")
            return None

    img = await draw_gacha_card(data, pool_filter=pool_filter)
    await bot.send(img)

    # 返回紧凑结构化文本摘要供 to_ai 使用
    summary_parts: list[str] = [
        f"UID={uid}({get_region_label(data.region)})"
    ]
    for pid in sort_pool_ids(list(data.pools.keys())):
        if pool_filter and pid != pool_filter:
            continue
        rows = data.pools.get(pid, [])
        if not rows:
            continue
        st = compute_pool_stats(pid, rows, data.history_gaps.get(pid))
        summary_parts.append(
            f"{st.pool_name}:共{st.total}抽,5星{st.five_star_count}个,已垫{st.current_pity}抽"
        )
    return " | ".join(summary_parts)


@sv_silver_gacha.on_fullmatch(("导出抽卡记录", "导出破幕记录", "抽卡导出"), block=True)
async def export_gacha_records(bot: Bot, ev: Event) -> None:
    uid = await _require_bound_uid(bot, ev)
    if not uid:
        return

    raw = await asyncio.to_thread(export_gacha_bytes, uid)
    if raw is None:
        p = silver_prefix()
        await bot.send(
            f"[白银之城] UID [{uid}] 暂无可导出的抽卡记录，请先发送 {p}抽卡帮助 导入。"
        )
        return

    filename = f"silver_gacha_{uid}.json"
    await bot.send(MessageSegment.file(raw, filename))


@sv_silver_gacha.on_command(("删除抽卡记录", "清空抽卡记录", "删除破幕记录"), block=True)
async def remove_gacha_records(bot: Bot, ev: Event) -> None:
    uid = await _require_bound_uid(bot, ev)
    if not uid:
        return

    p = silver_prefix()
    confirm = ev.text.strip()
    if confirm not in ("确认", "确定", "confirm", "YES", "yes"):
        await bot.send(
            f"[白银之城] 即将删除 UID [{uid}] 的本地抽卡记录（删除前会自动备份）。\n"
            f"请发送 `{p}删除抽卡记录 确认` 完成操作。"
        )
        return

    deleted = await asyncio.to_thread(delete_gacha_data, uid)
    if not deleted:
        await bot.send(f"[白银之城] UID [{uid}] 当前没有本地抽卡记录可删除。")
        return

    await bot.send(f"[白银之城] 已删除 UID [{uid}] 的抽卡记录（旧记录已自动备份至 backup 目录）✅")
