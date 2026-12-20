from __future__ import annotations

import random
import asyncio

from gsuid_core.sv import SV
from gsuid_core.aps import scheduler
from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event

from ..silver_config.silver_config import SilverConfig
from ..utils.resource.git_resource import update_resources
from ..utils.resource.official_chars import sync_official_chars_cache

sv_silver_resource = SV("silver资源", pm=1)


@sv_silver_resource.on_fullmatch(("下载全部资源", "强制下载全部资源", "更新资源"), block=True)
async def send_update_resource_msg(bot: Bot, ev: Event) -> None:
    is_force = "强制" in ev.raw_text
    await bot.send("[白银之城] 正在同步 SilverMeta 资源仓，请稍候...")
    result = await update_resources(is_force=is_force, silent=False)
    lines = [f"[白银之城] {result['message']}"]
    if SilverConfig.get_config("SilverOfficialCharsAutoSync").data:
        official_res = await sync_official_chars_cache(silent=False)
        lines.append(str(official_res["message"]))
    await bot.send("\n".join(lines))


def _parse_sync_time(raw_val: object) -> tuple[int, int] | None:
    if isinstance(raw_val, (list, tuple)) and len(raw_val) == 2:
        try:
            hour, minute = int(raw_val[0]), int(raw_val[1])
            if 0 <= hour < 24 and 0 <= minute < 60:
                return hour, minute
        except (TypeError, ValueError):
            return None
    if isinstance(raw_val, str) and ":" in raw_val:
        parts = raw_val.strip().split(":", 1)
        try:
            hour, minute = int(parts[0]), int(parts[1])
            if 0 <= hour < 24 and 0 <= minute < 60:
                return hour, minute
        except (TypeError, ValueError):
            return None
    return None


async def auto_sync_resources() -> None:
    if not SilverConfig.get_config("SilverResourceAutoSync").data:
        return
    delay_seconds = random.randint(0, 1800)
    if delay_seconds:
        await asyncio.sleep(delay_seconds)
    logger.info("[SilverUID] 定时任务：开始同步 SilverMeta 资源仓...")
    await update_resources(is_force=False, silent=False)
    if SilverConfig.get_config("SilverOfficialCharsAutoSync").data:
        await sync_official_chars_cache(silent=False)


_sync_time = _parse_sync_time(SilverConfig.get_config("SilverResourceSyncTime").data)
if _sync_time is not None and SilverConfig.get_config("SilverResourceAutoSync").data:
    scheduler.add_job(
        auto_sync_resources,
        "cron",
        id="silver_resource_sync",
        hour=_sync_time[0],
        minute=_sync_time[1],
        replace_existing=True,
    )
