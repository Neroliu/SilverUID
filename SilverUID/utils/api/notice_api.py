from __future__ import annotations

from enum import Enum
from typing import Any

import httpx
from pydantic import Field, BaseModel, ConfigDict, field_validator

from ..constants import (
    SILVER_API_BASE_URL,
    SILVER_DEFAULT_LANG,
    SILVER_WEB_BASE_URL,
    SILVER_HTTP_USER_AGENT,
    SILVER_NEWS_DETAIL_WEB_URL,
)


class NoticeAPIError(Exception):
    """白银之城官网公告接口异常。"""

    def __init__(self, message: str, *, code: int | None = None):
        super().__init__(message)
        self.message = message
        self.code = code


class SilverNoticeCategory(str, Enum):
    NEWS = "news"
    EVENTS = "events"
    ANNOUNCEMENTS = "announcements"

    @property
    def label(self) -> str:
        if self is SilverNoticeCategory.NEWS:
            return "资讯"
        if self is SilverNoticeCategory.EVENTS:
            return "活动"
        return "公告"


CATEGORY_LABELS: dict[str, str] = {
    SilverNoticeCategory.NEWS.value: "资讯",
    SilverNoticeCategory.EVENTS.value: "活动",
    SilverNoticeCategory.ANNOUNCEMENTS.value: "公告",
}


class NoticeItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    title: str = ""
    desc: str = ""
    cover: str = ""
    banner_img: str = ""
    category: str = ""
    show_time: int = 0
    publish_date: str = ""
    content: str = ""
    tag: str = ""

    @field_validator("id", "show_time", mode="before")
    @classmethod
    def _coerce_int(cls, v: Any) -> int:
        if v is None or v == "":
            return 0
        return int(v)

    @property
    def category_label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.tag or "官方")

    @property
    def preview_url(self) -> str:
        return self.banner_img or self.cover

    @property
    def web_url(self) -> str:
        return f"{SILVER_NEWS_DETAIL_WEB_URL}?id={self.id}"


class _NewsListData(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    items: list[NoticeItem] = Field(default_factory=list, alias="list")
    total_page: int = 1
    current_page: int = 1

    @field_validator("total_page", "current_page", mode="before")
    @classmethod
    def _coerce_page(cls, v: Any) -> int:
        if v is None or v == "":
            return 1
        return int(v)


class SilverNoticeAPI:
    """《白银之城》国服官网新闻/活动/公告匿名接口客户端。"""

    def __init__(
        self,
        base_url: str = SILVER_API_BASE_URL,
        *,
        timeout: float = 15.0,
    ):
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": SILVER_HTTP_USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Referer": f"{SILVER_WEB_BASE_URL}/zh-cn/news",
        }

    async def _get_json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=True,
                headers=self._headers(),
            ) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                payload = resp.json()
        except httpx.HTTPError as exc:
            raise NoticeAPIError(f"请求官网公告接口失败: {exc}") from exc
        except ValueError as exc:
            raise NoticeAPIError(f"官网公告接口返回非 JSON 数据: {exc}") from exc

        if not isinstance(payload, dict):
            raise NoticeAPIError("官网公告接口返回结构异常")

        code = payload.get("code")
        if code != 0:
            desc = str(payload.get("desc") or payload.get("msg") or "未知错误")
            raise NoticeAPIError(f"官网公告接口返回错误 ({code}): {desc}", code=code if isinstance(code, int) else None)

        data = payload.get("data")
        if not isinstance(data, dict):
            raise NoticeAPIError("官网公告接口缺少 data 字段")
        return data

    async def get_news_list(
        self,
        category: SilverNoticeCategory | None = None,
        *,
        page: int = 1,
        size: int = 4,
        lang: str = SILVER_DEFAULT_LANG,
    ) -> list[NoticeItem]:
        params: dict[str, str] = {
            "lang": lang,
            "page": str(page),
            "size": str(size),
        }
        if category is not None:
            params["type"] = category.value

        data = await self._get_json("/home/news_list", params)
        parsed = _NewsListData.model_validate(data)
        return parsed.items

    async def get_news_detail(self, notice_id: int) -> NoticeItem:
        data = await self._get_json("/home/news_detail", {"id": str(notice_id)})
        if not data or not data.get("id"):
            raise NoticeAPIError(f"未找到编号为 {notice_id} 的官方公告")
        return NoticeItem.model_validate(data)


silver_notice_api = SilverNoticeAPI()
