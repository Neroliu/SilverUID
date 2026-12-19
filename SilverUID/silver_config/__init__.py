from __future__ import annotations

from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msgs import ConfigMsg, send_silver_notify
from .guide_config import (
    load_guide_config,
    save_guide_config,
    parse_provider_names,
)
from ..utils.resource.guide_meta import GUIDE_META

sv_silver_config = SV("silver配置", priority=3)


@sv_silver_config.on_prefix(("设置排除攻略", "排除攻略"), block=True)
async def set_excluded_guide_providers(bot: Bot, ev: Event) -> None:
    if not ev.group_id:
        return await send_silver_notify(bot, ev, ConfigMsg.GROUP_ONLY)
    if ev.user_pm > 3:
        return await send_silver_notify(bot, ev, ConfigMsg.ADMIN_ONLY)

    raw_text = ev.text.strip()
    guide_config = load_guide_config()
    gid = str(ev.group_id)

    if not raw_text or raw_text in ("清空", "重置", "无", "none", "clear"):
        if gid in guide_config:
            del guide_config[gid]
            save_guide_config(guide_config)
        return await send_silver_notify(bot, ev, ConfigMsg.cleared(gid))

    raw_providers = parse_provider_names(raw_text)
    if not raw_providers:
        return await send_silver_notify(bot, ev, ConfigMsg.EMPTY_PROVIDER)

    normalized = list(dict.fromkeys(GUIDE_META.canonical_provider_name(p) for p in raw_providers))
    guide_config[gid] = normalized
    if not save_guide_config(guide_config):
        return await send_silver_notify(bot, ev, ConfigMsg.SAVE_FAILED)

    await send_silver_notify(bot, ev, ConfigMsg.updated(gid, normalized))
