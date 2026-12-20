from __future__ import annotations

from gsuid_core.utils.plugins_config.models import (
    GSC,
    GsIntConfig,
    GsStrConfig,
    GsBoolConfig,
    GsTimeConfig,
    GsListStrConfig,
)

from ..utils.constants import (
    DEFAULT_GUIDE_PROVIDERS,
    DEFAULT_RESOURCE_CNB_URL,
    DEFAULT_RESOURCE_GITHUB_URL,
)

try:
    from gsuid_core.utils.plugins_config.models import GsTimeRConfig

    _resource_sync_time: GSC = GsTimeRConfig(
        "定时同步资源时间",
        "每天自动同步 SilverMeta 资源仓的时间（时, 分），带随机延迟，重启后生效",
        (4, 0),
    )
except ImportError:
    _resource_sync_time = GsTimeConfig(
        "定时同步资源时间",
        "每天自动同步 SilverMeta 资源仓的时间（HH:MM），带随机延迟，重启后生效",
        "04:00",
    )

CONFIG_DEFAULT: dict[str, GSC] = {
    "SilverGuide": GsListStrConfig(
        "角色攻略图提供方",
        "查询角色攻略时启用的提供方；选 all 时自动包含全部远端及自定义提供方",
        data=["all"],
        options=["all", *DEFAULT_GUIDE_PROVIDERS.keys()],
    ),
    "SilverGuideMaxSize": GsIntConfig(
        "攻略图片最大大小(MB)",
        "发送攻略图前自动转为 JPG 格式，超过此大小时阶梯降质压缩，单位 MB",
        2,
        max_value=50,
    ),
    "SilverResourceCNBUrl": GsStrConfig(
        "资源仓 CNB 镜像地址",
        "优先拉取的 CNB 镜像仓地址（例如 https://cnb.cool/<组织>/SilverMeta.git），留空则直接走 GitHub 地址",
        DEFAULT_RESOURCE_CNB_URL,
    ),
    "SilverResourceUrl": GsStrConfig(
        "资源仓 GitHub 地址",
        "SilverMeta 静态资源仓地址（CNB 未配置或失败时自动回退到此地址）；留空则仅使用本地自定义攻略",
        DEFAULT_RESOURCE_GITHUB_URL,
    ),
    "SilverResourceAutoSync": GsBoolConfig(
        "开启定时同步资源",
        "每天定时从资源仓增量拉取最新角色元数据与攻略图",
        True,
    ),
    "SilverResourceSyncTime": _resource_sync_time,
    "SilverAnnOpen": GsBoolConfig(
        "公告推送总开关",
        "关闭后将不再向已订阅群聊推送白银之城官方新公告",
        True,
    ),
    "SilverAnnCheckMinutes": GsIntConfig(
        "公告检测间隔（分钟）",
        "定时轮询白银之城官网公告的间隔（分钟），范围 1-60，重启后生效",
        10,
        max_value=60,
    ),
    "SilverOfficialCharsAutoSync": GsBoolConfig(
        "每日检查官网角色与头像",
        "每天定时检查白银之城官网角色介绍页并增量缓存角色名称与头像（同时随资源更新执行）",
        True,
    ),
    "SilverServerUrl": GsStrConfig(
        "抽卡服务域名（参考 XW 登录域名）",
        "填写反代/穿透后的公网域名或地址（如 bot.example.com 或 https://bot.example.com:8765）；未写协议时自动补 https://，用于一键抽卡脚本分发与自动回传",
        "",
        secret=True,
    ),
    "SilverUseCoreHostFallback": GsBoolConfig(
        "未填域名时回退 Core 本机地址",
        "开启且【抽卡服务域名】留空时，回退使用 GsCore 的 HOST:PORT（仅建议局域网/本机自用；绝不自动探测公网 IP）",
        False,
    ),
    "SilverGachaUploadTTL": GsIntConfig(
        "抽卡直传凭证有效期（秒）",
        "用户发送抽卡帮助后签发的一次性上传 Token 有效时长（秒），默认 600 秒，上限 1800 秒",
        600,
        max_value=1800,
    ),
    "SilverGachaAllowGroupToken": GsBoolConfig(
        "允许群聊签发一键直传命令",
        "关闭时仅在私聊签发带一次性上传 Token 的一键命令，防止群聊中他人误用；开启后群聊也可直接获取",
        False,
    ),
    "SilverGachaAutoSendCard": GsBoolConfig(
        "自动上传后主动推送抽卡图",
        "用户执行 PowerShell 脚本自动上传抽卡记录后，Bot 是否主动推送最新抽卡记录统计图",
        True,
    ),
    "SilverGachaHideUid": GsBoolConfig(
        "抽卡记录图 UID 脱敏",
        "开启后抽卡记录卡片顶部展示的 UID 中间数字将自动打码",
        False,
    ),
}
