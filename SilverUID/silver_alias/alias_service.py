from __future__ import annotations

from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..utils.msgs import AliasMsg, send_silver_notify
from ..utils.name_convert import CHARS


async def run_alias_action(
    bot: Bot,
    ev: Event,
    action: str,
    name: str,
    new_alias: str,
) -> None:
    if not name or not new_alias:
        return await send_silver_notify(bot, ev, AliasMsg.EMPTY_NAME_OR_ALIAS)

    std_name = CHARS.name_of(name)
    entity_id = CHARS.id_of(std_name) if std_name else None
    if not std_name or not entity_id:
        return await send_silver_notify(bot, ev, AliasMsg.NOT_FOUND.format(name=name))

    if action == "添加":
        existing_name = CHARS.name_of(new_alias)
        if existing_name is not None:
            return await send_silver_notify(
                bot,
                ev,
                AliasMsg.ALIAS_IN_USE.format(alias=new_alias, name=existing_name),
            )
        CHARS.add_alias(entity_id, new_alias)
        return await send_silver_notify(
            bot,
            ev,
            AliasMsg.ADD_SUCCESS.format(name=std_name, alias=new_alias),
        )

    if action == "删除":
        if not CHARS.remove_alias(entity_id, new_alias):
            return await send_silver_notify(
                bot,
                ev,
                AliasMsg.ALIAS_NOT_REMOVABLE.format(alias=new_alias),
            )
        return await send_silver_notify(
            bot,
            ev,
            AliasMsg.DEL_SUCCESS.format(name=std_name, alias=new_alias),
        )

    return await send_silver_notify(bot, ev, AliasMsg.INVALID_ACTION)


async def run_alias_list(bot: Bot, ev: Event, name: str) -> None:
    if not name:
        return await send_silver_notify(bot, ev, AliasMsg.usage_list())

    std_name = CHARS.name_of(name)
    if not std_name:
        return await send_silver_notify(bot, ev, AliasMsg.NOT_FOUND.format(name=name))

    aliases = CHARS.aliases_of(std_name)
    if not aliases:
        return await send_silver_notify(bot, ev, AliasMsg.NOT_FOUND.format(name=name))

    await send_silver_notify(
        bot,
        ev,
        f"角色【{std_name}】别名列表：\n" + "\n".join(aliases),
    )
