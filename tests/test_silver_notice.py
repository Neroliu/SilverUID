from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from SilverUID.silver_notice import check_silver_notice_state
from SilverUID.silver_notice.utils import format_show_time, extract_detail_blocks
from SilverUID.utils.api.notice_api import NoticeItem
from SilverUID.silver_config.ann_config import get_ann_ids, set_ann_ids
from SilverUID.silver_notice.notice_card import draw_notice_list_img, draw_notice_detail_img


def test_extract_detail_blocks_preserves_headings_text_and_images() -> None:
    post = NoticeItem(
        id=53,
        title="《白银之城》工作室信笺",
        desc="摘要兜底",
        cover="https://tinystatic.happyelements.cn/cover.png",
        category="news",
        show_time=1797661560,
        publish_date="2026-12-19",
        content=(
            "<p>大家好：</p>"
            "<p>第一段内容。<br><img src='https://tinystatic.happyelements.cn/inline.png'></p>"
            "<h1>◇【破幕补充说明】</h1>"
            "<h2>- 关于破幕 -</h2>"
            "<ul><li>条目一</li><li>· 条目二</li></ul>"
        ),
    )

    blocks = extract_detail_blocks(post)
    assert blocks == [
        ("text", "大家好："),
        ("text", "第一段内容。"),
        ("image", "https://tinystatic.happyelements.cn/inline.png"),
        ("heading", "◇【破幕补充说明】"),
        ("subheading", "- 关于破幕 -"),
        ("text", "· 条目一"),
        ("text", "· 条目二"),
    ]
    assert post.web_url == "https://www.silverpalace.cn/zh-cn/newsDetail?id=53"
    assert post.category_label == "资讯"
    assert format_show_time(0, "2026-12-19") == "2026-12-19"


def test_extract_detail_blocks_falls_back_to_desc_and_cover() -> None:
    post = NoticeItem(
        id=50,
        title="稳定剂特殊补给",
        desc="一份来自斜角诊所的包裹。",
        cover="https://tinystatic.happyelements.cn/cover.png",
        category="announcements",
        content="",
    )
    blocks = extract_detail_blocks(post)
    assert blocks == [
        ("image", "https://tinystatic.happyelements.cn/cover.png"),
        ("text", "一份来自斜角诊所的包裹。"),
    ]


def test_ann_ids_persistence_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "ann_data.json"
    assert get_ann_ids(path) == []
    assert set_ann_ids([50, 53, 51, 53], path) is True
    assert get_ann_ids(path) == [53, 51, 50]


def test_render_notice_list_and_detail_offline(tmp_path: Path) -> None:
    sample = NoticeItem(
        id=53,
        title="《白银之城》工作室信笺",
        desc="致各位侦探的一封信。",
        category="news",
        show_time=1797661560,
        publish_date="2026-12-19",
        content="<p>亲爱的侦探：</p><h1>◇【更新说明】</h1><p>感谢支持！</p>",
    )
    columns = {"资讯": [sample], "活动": [], "公告": []}

    list_img = asyncio.run(draw_notice_list_img(columns, cache_dir=tmp_path))
    assert isinstance(list_img, (bytes, str)) and len(list_img) > 100

    detail_img = asyncio.run(draw_notice_detail_img(sample, cache_dir=tmp_path))
    assert isinstance(detail_img, (bytes, str)) and len(detail_img) > 100


def test_check_silver_notice_state_baseline_push_and_retry(tmp_path: Path) -> None:
    ann_path = tmp_path / "ann_data.json"
    now_ts = 1797680000.0

    fake_sub = AsyncMock()
    fake_sub.group_id = "10001"
    fake_sub.send = AsyncMock()

    old_post = NoticeItem(id=52, title="旧公告", category="announcements", show_time=int(now_ts - 600))
    new_post = NoticeItem(id=53, title="新公告", category="news", show_time=int(now_ts - 60), content="<p>正文</p>")
    stale_post = NoticeItem(id=40, title="超窗旧公告", category="news", show_time=int(now_ts - 24 * 3600))

    # 1. 首次轮询：记录基线不推送
    with (
        patch("SilverUID.silver_notice.list_subscribers", AsyncMock(return_value=[fake_sub])),
        patch("SilverUID.silver_notice.get_latest_notices", AsyncMock(return_value=[old_post])),
    ):
        pushed = asyncio.run(check_silver_notice_state(ann_data_path=ann_path, now_ts=now_ts, send_delay_range=(0, 0)))
    assert pushed == []
    assert get_ann_ids(ann_path) == [52]
    fake_sub.send.assert_not_awaited()

    # 2. 新公告发布：推送 new_post，忽略超过 12 小时窗口的 stale_post
    with (
        patch("SilverUID.silver_notice.list_subscribers", AsyncMock(return_value=[fake_sub])),
        patch("SilverUID.silver_notice.get_latest_notices", AsyncMock(return_value=[new_post, old_post, stale_post])),
        patch("SilverUID.silver_notice.silver_notice_api.get_news_detail", AsyncMock(return_value=new_post)),
        patch("SilverUID.silver_notice.draw_notice_detail_img", AsyncMock(return_value=b"fake-img")),
    ):
        pushed = asyncio.run(check_silver_notice_state(ann_data_path=ann_path, now_ts=now_ts, send_delay_range=(0, 0)))
    assert pushed == [53]
    assert set(get_ann_ids(ann_path)) == {53, 52, 40}
    fake_sub.send.assert_awaited_once_with(b"fake-img")

    # 3. 推送全失败时回滚新 ID，便于下次重试
    another_post = NoticeItem(id=54, title="重试公告", category="events", show_time=int(now_ts - 30))
    fake_sub.send = AsyncMock(side_effect=RuntimeError("network down"))
    with (
        patch("SilverUID.silver_notice.list_subscribers", AsyncMock(return_value=[fake_sub])),
        patch("SilverUID.silver_notice.get_latest_notices", AsyncMock(return_value=[another_post, new_post])),
        patch("SilverUID.silver_notice.silver_notice_api.get_news_detail", AsyncMock(return_value=another_post)),
        patch("SilverUID.silver_notice.draw_notice_detail_img", AsyncMock(return_value=b"fake-img")),
    ):
        pushed = asyncio.run(check_silver_notice_state(ann_data_path=ann_path, now_ts=now_ts, send_delay_range=(0, 0)))
    assert pushed == []
    assert 54 not in get_ann_ids(ann_path)
