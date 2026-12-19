from __future__ import annotations

import asyncio

from gsuid_core.logger import logger
from gsuid_core.server import on_core_start

from ..silver_notice.utils import cleanup_old_notice_cache
from ..utils.resource.git_resource import start_resources
from ..utils.resource.RESOURCE_PATH import NOTICE_CACHE_PATH


@on_core_start
async def all_start() -> None:
    await start_resources()
    cleaned = await asyncio.to_thread(cleanup_old_notice_cache, NOTICE_CACHE_PATH)
    if cleaned:
        logger.info(f"[SilverUID] 已清理过期公告图片缓存 {cleaned} 个")
    logger.success("[SilverUID] 启动完成 ✅")
