from __future__ import annotations

import asyncio

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event

from ..utils.msgs import NoticeMsg, send_silver_notify
from .notice_card import draw_notice_list_img, draw_notice_detail_img
from ..utils.msgs.buttons import notice_list_buttons, notice_detail_buttons
from ..utils.api.notice_api import (
    NoticeItem,
    NoticeAPIError,
    SilverNoticeCategory,
    silver_notice_api,
)

LIST_COUNT = 4
NOTICE_CATEGORIES: tuple[SilverNoticeCategory, ...] = (
    SilverNoticeCategory.NEWS,
    SilverNoticeCategory.EVENTS,
    SilverNoticeCategory.ANNOUNCEMENTS,
)


async def get_all_notice_columns() -> dict[str, list[NoticeItem]]:
    """并发拉取资讯、活动、公告三栏最新条目。"""
    tasks = [
        silver_notice_api.get_news_list(cat, page=1, size=LIST_COUNT)
        for cat in NOTICE_CATEGORIES
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    columns: dict[str, list[NoticeItem]] = {}
    first_error: NoticeAPIError | None = None
    for cat, res in zip(NOTICE_CATEGORIES, results):
        if isinstance(res, BaseException):
            if isinstance(res, NoticeAPIError) and first_error is None:
                first_error = res
            logger.warning(f"[SilverUID·公告] 拉取栏目【{cat.label}】失败: {res}")
            columns[cat.label] = []
        else:
            columns[cat.label] = res[:LIST_COUNT]

    if not any(columns.values()) and first_error is not None:
        raise first_error
    return columns


async def get_latest_notices(size: int = 12) -> list[NoticeItem]:
    """拉取官网不区分栏目的最新公告列表（供定时轮询对比新发布条目）。"""
    return await silver_notice_api.get_news_list(None, page=1, size=size)


async def get_notice(bot: Bot, ev: Event) -> None:
    text = ev.text.strip().lstrip("#").strip()

    try:
        if not text:
            columns = await get_all_notice_columns()
            if not any(columns.values()):
                return await send_silver_notify(bot, ev, NoticeMsg.EMPTY)
            img = await draw_notice_list_img(columns)
            sample_ids: list[int] = []
            for items in columns.values():
                if items:
                    sample_ids.append(items[0].id)
            await bot.send_option(img, notice_list_buttons(sample_ids))
            return

        if not text.isdigit():
            await send_silver_notify(bot, ev, NoticeMsg.INVALID_ID)
            return

        post = await silver_notice_api.get_news_detail(int(text))
        img = await draw_notice_detail_img(post)
        await bot.send_option(img, notice_detail_buttons(post.web_url))  # type: ignore[arg-type]
        return
    except NoticeAPIError as error:
        logger.warning(f"[SilverUID·公告] 获取公告失败: {error.message}")
        await send_silver_notify(bot, ev, NoticeMsg.LOAD_FAILED)
