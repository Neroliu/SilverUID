from __future__ import annotations

import re
import time
from pathlib import Path
from datetime import datetime

from bs4 import BeautifulSoup
from bs4.element import Tag, NavigableString

from ..utils.api.notice_api import NoticeItem

_MULTI_SPACE_RE = re.compile(r"[ \t]+")


def format_show_time(show_time: int, publish_date: str = "") -> str:
    if show_time > 0:
        return datetime.fromtimestamp(show_time).strftime("%Y-%m-%d %H:%M")
    if publish_date:
        return publish_date
    return "未知时间"


def _normalize_inline(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _walk_inline_nodes(node: Tag, out_blocks: list[tuple[str, str]], text_kind: str = "text") -> None:
    text_buf: list[str] = []

    def flush() -> None:
        if not text_buf:
            return
        joined = _normalize_inline("".join(text_buf))
        text_buf.clear()
        for line in joined.splitlines():
            if line:
                out_blocks.append((text_kind, line))

    for child in node.children:
        if isinstance(child, NavigableString):
            text_buf.append(str(child))
            continue
        if not isinstance(child, Tag):
            continue
        tag_name = child.name.lower()
        if tag_name == "br":
            text_buf.append("\n")
        elif tag_name == "img":
            src = str(child.get("src") or "").strip()
            if src.startswith(("http://", "https://")):
                flush()
                out_blocks.append(("image", src))
        elif tag_name in ("script", "style"):
            continue
        else:
            _walk_inline_nodes(child, out_blocks, text_kind=text_kind)

    flush()


def extract_detail_blocks(post: NoticeItem) -> list[tuple[str, str]]:
    """把官网公告的 HTML 正文解析为有序块列表：(kind, value)。

    kind 取值："heading" | "subheading" | "text" | "image"。
    """
    blocks: list[tuple[str, str]] = []
    if post.content:
        soup = BeautifulSoup(post.content, "html.parser")
        body = soup.body or soup
        for child in body.children:
            if isinstance(child, NavigableString):
                cleaned = _normalize_inline(str(child))
                for line in cleaned.splitlines():
                    blocks.append(("text", line))
                continue
            if not isinstance(child, Tag):
                continue
            tag_name = child.name.lower()
            if tag_name in ("script", "style"):
                continue
            if tag_name == "h1":
                _walk_inline_nodes(child, blocks, text_kind="heading")
            elif tag_name in ("h2", "h3", "h4"):
                _walk_inline_nodes(child, blocks, text_kind="subheading")
            elif tag_name in ("ul", "ol"):
                for li in child.find_all("li", recursive=False):
                    sub_blocks: list[tuple[str, str]] = []
                    _walk_inline_nodes(li, sub_blocks, text_kind="text")
                    for idx, (k, v) in enumerate(sub_blocks):
                        if k == "text" and idx == 0 and not v.startswith(("·", "•", "-", "◆")):
                            blocks.append((k, f"· {v}"))
                        else:
                            blocks.append((k, v))
            elif tag_name == "img":
                src = str(child.get("src") or "").strip()
                if src.startswith(("http://", "https://")):
                    blocks.append(("image", src))
            else:
                _walk_inline_nodes(child, blocks, text_kind="text")

    if not any(kind != "image" for kind, _ in blocks) and post.desc:
        for line in _normalize_inline(post.desc).splitlines():
            blocks.append(("text", line))

    if not any(kind == "image" for kind, _ in blocks) and post.preview_url:
        blocks.insert(0, ("image", post.preview_url))

    return blocks


def cleanup_old_notice_cache(cache_dir: Path, *, keep_days: int = 14) -> int:
    """清理超过 keep_days 天的公告图片缓存，返回删除文件数。"""
    if not cache_dir.is_dir():
        return 0
    cutoff = time.time() - keep_days * 86400
    removed = 0
    for file in cache_dir.iterdir():
        if not file.is_file():
            continue
        try:
            if file.stat().st_mtime < cutoff:
                file.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed
