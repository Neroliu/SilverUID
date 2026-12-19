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
META_GUIDE_META_PATH: Path = META_PATH / "guide_meta.json"
META_GUIDE_PATH: Path = META_PATH / "guide"

# 用户态别名（可写，与远端 char_meta.json 分离）
ALIAS_PATH: Path = MAIN_PATH / "alias"
USER_CHAR_ALIAS_PATH: Path = ALIAS_PATH / "char_alias.json"

# 用户自定义攻略图目录（按提供方名称建子目录，与远端同步目录合并读取）
CUSTOM_PATH: Path = MAIN_PATH / "custom"
GUIDE_CUSTOM_PATH: Path = CUSTOM_PATH / "guide"

# 缓存目录
CACHE_PATH: Path = MAIN_PATH / "cache"
NOTICE_CACHE_PATH: Path = CACHE_PATH / "notice"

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
        CACHE_PATH,
        NOTICE_CACHE_PATH,
    ):
        path.mkdir(parents=True, exist_ok=True)


init_dir()
