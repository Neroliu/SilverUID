from __future__ import annotations

from gsuid_core.bot import Bot
from gsuid_core.models import Event

from ..prefix import silver_prefix

TITLE = "[白银之城]\n"


class GuideMsg:
    CHAR_NOT_FOUND = "未找到角色【{char_name}】，请检查名称"
    EMPTY = "【{name}】暂无可用攻略图"
    NO_PROVIDERS = "当前没有可用的攻略提供方，请先同步资源或放入本地自定义攻略"

    @classmethod
    def not_found_with_suggestions(cls, char_name: str, suggestions: list[str]) -> str:
        joined = "、".join(suggestions)
        return f"未找到角色【{char_name}】，你可能想找：{joined}"


class AliasMsg:
    EMPTY_NAME_OR_ALIAS = "角色名或别名不能为空"
    INVALID_ACTION = "无效的操作，请检查指令"
    NOT_FOUND = "【{name}】不存在于角色列表中，请检查名称"
    ALIAS_IN_USE = "别名【{alias}】已被角色【{name}】占用"
    ALIAS_NOT_REMOVABLE = "别名【{alias}】不存在或为预置别名，无法删除"
    ADD_SUCCESS = "成功为角色【{name}】添加别名【{alias}】"
    DEL_SUCCESS = "成功为角色【{name}】删除别名【{alias}】"

    @classmethod
    def usage_list(cls) -> str:
        p = silver_prefix()
        return f"用法：{p}<角色名>别名 或 {p}<角色名>别名列表，例如 {p}厄什栗别名"


class ConfigMsg:
    GROUP_ONLY = "请在群聊中进行群攻略排除设置"
    ADMIN_ONLY = "排除攻略设置仅限群管理员或 Bot 主人操作"
    EMPTY_PROVIDER = "未识别到有效的攻略提供方名称"
    SAVE_FAILED = "保存群排除攻略设置失败，请查看后台日志"

    @classmethod
    def cleared(cls, group_id: str) -> str:
        return f"群【{group_id}】已清空排除攻略设置"

    @classmethod
    def updated(cls, group_id: str, providers: list[str]) -> str:
        lines = "\n".join(f"  - {p}" for p in providers)
        return f"群【{group_id}】已设置排除攻略提供方：\n{lines}"


class NoticeMsg:
    SUBSCRIBE_GROUP_ONLY = "请在群聊中订阅官方公告"
    UNSUBSCRIBE_GROUP_ONLY = "请在群聊中取消订阅官方公告"
    PUSH_CLOSED = "官方公告推送总开关已关闭"
    ALREADY_SUBSCRIBED = "本群已经订阅了白银之城官方公告"
    SUBSCRIBED = "本群已成功订阅白银之城官方公告"
    UNSUBSCRIBED = "本群已取消订阅白银之城官方公告"
    NOT_SUBSCRIBED = "本群尚未订阅白银之城官方公告"
    EMPTY = "当前暂无可用的官方公告"
    INVALID_ID = "请输入正确的数字公告 ID，例如：公告 53"
    LOAD_FAILED = "官方公告暂时无法获取，请稍后再试"


async def send_silver_notify(
    bot: Bot,
    ev: Event,
    msg: str,
    *,
    need_at: bool = True,
) -> None:
    at_sender = need_at and bool(ev.group_id)
    await bot.send(f"{TITLE}{msg}", at_sender=at_sender)
