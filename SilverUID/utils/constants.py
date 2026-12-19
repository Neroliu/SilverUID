from __future__ import annotations

# 命令里用于匹配角色名 / 别名的通用模式
COMMAND_NAME_PATTERN: str = (
    r"[\u4e00-\u9fa5a-zA-Z0-9"
    r"\U0001F300-\U0001FAFF\U00002600-\U000027BF"
    r"\U00002B00-\U00002BFF\U00003200-\U000032FF"
    r"-—·()（）]{1,20}"
)

IMAGE_EXTS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp"})

DEFAULT_RESOURCE_GITHUB_URL: str = "https://github.com/Neroliu/SilverMeta.git"
DEFAULT_RESOURCE_CNB_URL: str = ""

# 默认攻略提供方：展示名 -> 资源仓子目录名（可被 SilverMeta/guide_meta.json 动态扩展/覆盖）
DEFAULT_GUIDE_PROVIDERS: dict[str, str] = {
    "叫我棉被": "JMWB",
    "梦轩dada": "MengXuan",
}

DEFAULT_PROVIDER_ALIASES: dict[str, list[str]] = {
    "叫我棉被": ["棉被"],
    "梦轩dada": ["梦轩"],
}

# 专题/榜单类通用攻略：标准文件名词干 -> 触发别名
DEFAULT_SPECIAL_GUIDES: dict[str, list[str]] = {
    "强度榜": ["强度榜", "节奏榜", "排行", "排行榜", "tier", "dps榜"],
    "开荒攻略": ["开荒", "开荒攻略", "新手", "新手攻略", "入坑"],
    "配队榜": ["配队榜", "配队推荐", "阵容", "阵容推荐"],
}

# 《白银之城》官方网站及公告 API（国服 zh-cn）
SILVER_WEB_BASE_URL: str = "https://www.silverpalace.cn"
SILVER_API_BASE_URL: str = f"{SILVER_WEB_BASE_URL}/server/index.php"
SILVER_NEWS_DETAIL_WEB_URL: str = f"{SILVER_WEB_BASE_URL}/zh-cn/newsDetail"
SILVER_DEFAULT_LANG: str = "zh-cn"
SILVER_HTTP_USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
