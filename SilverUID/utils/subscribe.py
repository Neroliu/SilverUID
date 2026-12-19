from __future__ import annotations

from gsuid_core.models import Event
from gsuid_core.subscribe import gs_subscribe
from gsuid_core.utils.database.models import Subscribe

TOPIC_NOTICE = "订阅白银之城公告"


async def subscribe_session(topic: str, ev: Event, *, extra_message: str = "") -> bool:
    """同一个群只保留一条订阅；重复订阅会刷新路由。返回此前是否已订阅。"""
    existed = await unsubscribe_session(topic, ev)
    await gs_subscribe.add_subscribe("session", topic, ev, extra_message=extra_message)
    return bool(existed)


async def unsubscribe_session(topic: str, ev: Event) -> int:
    if ev.group_id:
        return await Subscribe.delete_row(task_name=topic, group_id=ev.group_id)
    return await Subscribe.delete_row(task_name=topic, user_id=ev.user_id, bot_id=ev.bot_id)


async def list_subscribers(topic: str) -> list[Subscribe]:
    subs = await gs_subscribe.get_subscribe(topic)
    return list(subs) if subs else []
