from __future__ import annotations

import asyncio

from gsuid_core.logger import logger
from gsuid_core.server import on_core_start

from ..utils.background import create_background_task
from ..silver_notice.utils import cleanup_old_notice_cache
from ..silver_gacha.gacha_store import cleanup_old_upload_tmp
from ..silver_config.silver_config import SilverConfig
from ..utils.resource.git_resource import start_resources
from ..utils.resource.RESOURCE_PATH import NOTICE_CACHE_PATH, GACHA_UPLOAD_TMP_PATH
from ..utils.resource.official_chars import sync_official_chars_cache


@on_core_start
async def all_start() -> None:
    await start_resources()
    cleaned_notice = await asyncio.to_thread(cleanup_old_notice_cache, NOTICE_CACHE_PATH)
    if cleaned_notice:
        logger.info(f"[SilverUID] 已清理过期公告图片缓存 {cleaned_notice} 个")
    cleaned_tmp = await asyncio.to_thread(cleanup_old_upload_tmp, GACHA_UPLOAD_TMP_PATH)
    if cleaned_tmp:
        logger.info(f"[SilverUID] 已清理过期抽卡临时上传文件 {cleaned_tmp} 个")
    if SilverConfig.get_config("SilverOfficialCharsAutoSync").data:
        create_background_task(sync_official_chars_cache(silent=True))
    logger.success("[SilverUID] 启动完成 ✅")
