from __future__ import annotations

import time
import random
import asyncio
from pathlib import Path

from gsuid_core.sv import SV
from gsuid_core.aps import scheduler
from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event

from .notice import get_notice, get_latest_notices
from ..utils.msgs import NoticeMsg, send_silver_notify
from .notice_card import draw_notice_detail_img
from ..utils.subscribe import (
    TOPIC_NOTICE,
    list_subscribers,
    subscribe_session,
    unsubscribe_session,
)
from ..utils.api.notice_api import NoticeAPIError, silver_notice_api
from ..silver_config.ann_config import get_ann_ids, set_ann_ids
from ..silver_config.silver_config import SilverConfig

sv_silver_notice = SV("silver公告")
sv_silver_notice_sub = SV("订阅白银之城公告", pm=3)

_POLL_LOCK = asyncio.Lock()
_RECENT_WINDOW_SECONDS = 12 * 60 * 60


@sv_silver_notice.on_command(
    "公告",
    block=True,
    to_ai="""查询《白银之城》官方网站最新资讯、活动与公告列表，或按 ID 查看单条公告详情。

当用户问「白银之城最新公告 / 官方有什么新活动 / 看看公告 53」时调用。
Args:
    text: 留空查询三栏公告汇总列表；传入数字 ID（如 "53"）查询该条公告详情。
""",
)
async def send_silver_notice(bot: Bot, ev: Event) -> None:
    await get_notice(bot, ev)


@sv_silver_notice_sub.on_fullmatch("订阅公告", block=True)
async def sub_silver_notice(bot: Bot, ev: Event) -> None:
    if not ev.group_id:
        return await send_silver_notify(bot, ev, NoticeMsg.SUBSCRIBE_GROUP_ONLY)
    if not SilverConfig.get_config("SilverAnnOpen").data:
        return await send_silver_notify(bot, ev, NoticeMsg.PUSH_CLOSED)

    existed = await subscribe_session(TOPIC_NOTICE, ev, extra_message="")
    await send_silver_notify(
        bot,
        ev,
        NoticeMsg.ALREADY_SUBSCRIBED if existed else NoticeMsg.SUBSCRIBED,
    )


@sv_silver_notice_sub.on_fullmatch(("取消订阅公告", "退订公告"), block=True)
async def unsub_silver_notice(bot: Bot, ev: Event) -> None:
    if not ev.group_id:
        return await send_silver_notify(bot, ev, NoticeMsg.UNSUBSCRIBE_GROUP_ONLY)

    if await unsubscribe_session(TOPIC_NOTICE, ev):
        return await send_silver_notify(bot, ev, NoticeMsg.UNSUBSCRIBED)
    return await send_silver_notify(bot, ev, NoticeMsg.NOT_SUBSCRIBED)


async def check_silver_notice_state(
    *,
    ann_data_path: Path | None = None,
    now_ts: float | None = None,
    send_delay_range: tuple[float, float] = (1.0, 3.0),
) -> list[int]:
    """轮询官网最新公告并推送给全部已订阅群聊，返回本次成功推送的公告 ID 列表。"""
    if _POLL_LOCK.locked():
        logger.debug("[SilverUID·公告] 上一轮公告轮询尚未结束，跳过本轮")
        return []

    async with _POLL_LOCK:
        subs = await list_subscribers(TOPIC_NOTICE)
        if not subs:
            logger.debug("[SilverUID·公告] 暂无群订阅，跳过轮询")
            return []

        try:
            latest_posts = await get_latest_notices(size=12)
        except NoticeAPIError as error:
            logger.warning(f"[SilverUID·公告] 定时拉取公告列表失败: {error.message}")
            return []

        if not latest_posts:
            return []

        fresh_ids = [post.id for post in latest_posts]
        known_ids = get_ann_ids(ann_data_path)

        # 首次初始化只记录基线 ID，不刷屏历史公告
        if not known_ids:
            set_ann_ids(fresh_ids, ann_data_path)
            logger.info(f"[SilverUID·公告] 首次初始化记录 {len(fresh_ids)} 条公告基线，下轮起推送新公告")
            return []

        known_set = set(known_ids)
        cutoff_ts = int((now_ts if now_ts is not None else time.time()) - _RECENT_WINDOW_SECONDS)
        pending = [
            post
            for post in latest_posts
            if post.id not in known_set and (post.show_time == 0 or post.show_time >= cutoff_ts)
        ]

        if not pending:
            # 顺手把超出时间窗的旧 ID 也合入基线，避免重复检查
            if set(fresh_ids) - known_set:
                set_ann_ids(list(known_set | set(fresh_ids)), ann_data_path)
            logger.debug("[SilverUID·公告] 没有最新公告")
            return []

        # 先落盘合并集合；若某条详情拉取失败或全部群推送失败则回滚该 ID，下一轮重试
        merged_ids = set(known_set) | set(fresh_ids)
        set_ann_ids(list(merged_ids), ann_data_path)

        pushed_ids: list[int] = []
        retry_ids: set[int] = set()

        for post in reversed(pending):
            try:
                detail = await silver_notice_api.get_news_detail(post.id)
                img = await draw_notice_detail_img(detail)
            except Exception as error:
                logger.warning(f"[SilverUID·公告] 渲染公告详情失败 id={post.id}: {error!r}")
                retry_ids.add(post.id)
                continue

            delivered = 0
            for sub in subs:
                try:
                    await sub.send(img)  # type: ignore[arg-type]
                    delivered += 1
                except Exception as error:
                    logger.warning(
                        f"[SilverUID·公告] 推送失败 id={post.id} group={sub.group_id}: {error!r}"
                    )
                lo, hi = send_delay_range
                if hi > 0:
                    await asyncio.sleep(random.uniform(lo, hi))

            if delivered > 0:
                pushed_ids.append(post.id)
                logger.info(f"[SilverUID·公告] 公告 #{post.id}《{post.title}》推送完成: {delivered}/{len(subs)}")
            else:
                retry_ids.add(post.id)

        if retry_ids:
            set_ann_ids(list(merged_ids - retry_ids), ann_data_path)

        return pushed_ids


async def check_silver_notice_job() -> None:
    if not SilverConfig.get_config("SilverAnnOpen").data:
        return
    await check_silver_notice_state()


_raw_check_min = SilverConfig.get_config("SilverAnnCheckMinutes").data
try:
    _check_minutes = max(1, min(60, int(_raw_check_min)))
except (TypeError, ValueError):
    _check_minutes = 10

scheduler.add_job(
    check_silver_notice_job,
    "interval",
    minutes=_check_minutes,
    id="silver_notice_check",
    replace_existing=True,
)
