from __future__ import annotations

from PIL import Image

from gsuid_core.status.plugin_status import register_status

from ..utils.subscribe import TOPIC_NOTICE, list_subscribers
from ..silver_guide.guide import get_guide_stats
from ..utils.name_convert import CHARS
from ..utils.resource.RESOURCE_PATH import ICON_PATH


async def get_char_count() -> int:
    return CHARS.count()


async def get_provider_count() -> int:
    providers, _ = get_guide_stats()
    return providers


async def get_guide_image_count() -> int:
    _, images = get_guide_stats()
    return images


async def get_notice_sub_count() -> int:
    return len(await list_subscribers(TOPIC_NOTICE))


register_status(
    Image.open(ICON_PATH).convert("RGBA"),
    "SilverUID",
    {
        "收录角色": get_char_count,
        "攻略提供方": get_provider_count,
        "攻略图片": get_guide_image_count,
        "公告订阅群": get_notice_sub_count,
    },
)
