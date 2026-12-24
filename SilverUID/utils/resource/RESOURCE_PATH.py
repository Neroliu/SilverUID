from __future__ import annotations

from pathlib import Path

from gsuid_core.data_store import get_res_path

# 所有运行时数据与外部资源仓严格落在 data/SilverUID/ 下，不向插件源码目录写盘
MAIN_PATH: Path = get_res_path() / "SilverUID"

CONFIG_PATH: Path = MAIN_PATH / "config.json"
GUIDE_CONFIG_PATH: Path = MAIN_PATH / "guide_config.json"
ANN_DATA_PATH: Path = MAIN_PATH / "ann_data.json"

# 外部静态资源仓（SilverMeta）本地同步目录
META_PATH: Path = MAIN_PATH / "meta"
META_CHAR_PATH: Path = META_PATH / "char_meta.json"
META_MOTIVE_PATH: Path = META_PATH / "motive_meta.json"
META_GUIDE_META_PATH: Path = META_PATH / "guide_meta.json"
META_GUIDE_PATH: Path = META_PATH / "guide"
META_CHAR_AVATAR_PATH: Path = META_PATH / "char" / "avatar"
META_CHAR_HEAD_PATH: Path = META_PATH / "char" / "head"
META_CHAR_BUST_PATH: Path = META_PATH / "char" / "bust"
META_MOTIVE_ICON_PATH: Path = META_PATH / "motive" / "icon"
META_WIKI_PATH: Path = META_PATH / "wiki"
META_WIKI_CHARS_PATH: Path = META_WIKI_PATH / "characters.json"
META_WIKI_MOTIVES_PATH: Path = META_WIKI_PATH / "motives.json"

# 用户态别名（可写，与远端 char_meta.json 分离）
ALIAS_PATH: Path = MAIN_PATH / "alias"
USER_CHAR_ALIAS_PATH: Path = ALIAS_PATH / "char_alias.json"
USER_MOTIVE_ALIAS_PATH: Path = ALIAS_PATH / "motive_alias.json"

# 用户自定义攻略图目录（按提供方名称建子目录，与远端同步目录合并读取）
CUSTOM_PATH: Path = MAIN_PATH / "custom"
GUIDE_CUSTOM_PATH: Path = CUSTOM_PATH / "guide"

# 玩家持久化数据（按 UID 分目录，例如 players/{uid}/gacha_logs.json）
PLAYER_PATH: Path = MAIN_PATH / "players"

# 备份目录（抽卡记录修改/导入前自动备份）
BACKUP_PATH: Path = MAIN_PATH / "backup"
GACHA_BACKUP_PATH: Path = BACKUP_PATH / "gacha_backup"

# 临时目录（抽卡自动上传落盘，解析合并完成后立即清理）
TMP_PATH: Path = MAIN_PATH / "tmp"
GACHA_UPLOAD_TMP_PATH: Path = TMP_PATH / "gacha_upload"

# 缓存目录
CACHE_PATH: Path = MAIN_PATH / "cache"
NOTICE_CACHE_PATH: Path = CACHE_PATH / "notice"
OFFICIAL_CHARS_CACHE_PATH: Path = CACHE_PATH / "official_chars"
OFFICIAL_CHARS_META_CACHE: Path = OFFICIAL_CHARS_CACHE_PATH / "official_chars.json"
OFFICIAL_AVATAR_CACHE_PATH: Path = OFFICIAL_CHARS_CACHE_PATH / "avatar"
GACHA_TOKEN_DB_PATH: Path = CACHE_PATH / "gacha_upload_token.db"

# 插件随附只读兜底数据（不写入）
PLUGIN_ROOT: Path = Path(__file__).resolve().parents[3]
ICON_PATH: Path = PLUGIN_ROOT / "ICON.png"
DEFAULT_CHAR_META_PATH: Path = Path(__file__).resolve().parent / "default_chars.json"


def init_dir() -> None:
    for path in (
        MAIN_PATH,
        META_PATH,
        ALIAS_PATH,
        CUSTOM_PATH,
        GUIDE_CUSTOM_PATH,
        PLAYER_PATH,
        BACKUP_PATH,
        GACHA_BACKUP_PATH,
        TMP_PATH,
        GACHA_UPLOAD_TMP_PATH,
        CACHE_PATH,
        NOTICE_CACHE_PATH,
        OFFICIAL_CHARS_CACHE_PATH,
        OFFICIAL_AVATAR_CACHE_PATH,
    ):
        path.mkdir(parents=True, exist_ok=True)


init_dir()

try:
    from gsuid_core.utils.backup.hints import register_backup_path

    register_backup_path(
        "SilverUID",
        PLAYER_PATH,
        kind="user_data",
        desc="玩家抽卡记录数据",
    )
    register_backup_path(
        "SilverUID",
        ALIAS_PATH,
        kind="user_data",
        desc="用户自定义角色别名",
    )
    register_backup_path(
        "SilverUID",
        META_PATH,
        kind="regenerable",
        desc="SilverMeta 远端静态资源仓副本",
    )
    register_backup_path(
        "SilverUID",
        CACHE_PATH,
        kind="regenerable",
        desc="公告图片、官网角色头像与临时上传凭证缓存",
    )
    register_backup_path(
        "SilverUID",
        TMP_PATH,
        kind="regenerable",
        desc="抽卡自动上传临时目录",
    )
except ImportError:
    pass
