from __future__ import annotations

import asyncio
import hashlib
from io import BytesIO
from pathlib import Path
from collections.abc import Sequence

import httpx
import qrcode
from PIL import Image, ImageOps, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_M
from qrcode.image.pil import PilImage

from gsuid_core.logger import logger
from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .utils import format_show_time, extract_detail_blocks
from ..utils.prefix import silver_prefix
from ..utils.constants import SILVER_WEB_BASE_URL, SILVER_HTTP_USER_AGENT
from ..utils.api.notice_api import NoticeItem, SilverNoticeCategory
from ..utils.resource.RESOURCE_PATH import ICON_PATH, NOTICE_CACHE_PATH

WIDTH = 1080
PADDING = 36
GRID_GAP = 24
CARD_RADIUS = 20
TITLE_BANNER_H = 196
DETAIL_PAGE_LIMIT = 5000

# 白银之城配色：深海银灰抬头 + 象牙纸感卡片
COLOR_BG = (242, 244, 248)
COLOR_PANEL = (255, 255, 255)
COLOR_SHADOW = (218, 224, 234)
COLOR_DIVIDER = (214, 220, 230)
COLOR_GRAY = (206, 212, 222)
COLOR_HEADER_BG = (22, 28, 42)
COLOR_HEADER_ACCENT = (196, 208, 228)
COLOR_HEADER_SUB = (148, 163, 184)

COLOR_TITLE = (20, 26, 38)
COLOR_TEXT = (45, 55, 72)
COLOR_MUTED = (100, 116, 139)
COLOR_DARK = (17, 24, 39)
COLOR_WHITE = (255, 255, 255)

COLOR_NEWS = (59, 130, 246)
COLOR_EVENTS = (16, 185, 129)
COLOR_ANNOUNCEMENTS = (239, 68, 68)
COLOR_HEADING = (30, 64, 175)

FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont


def _category_color(label: str) -> tuple[int, int, int]:
    if label == "活动":
        return COLOR_EVENTS
    if label == "公告":
        return COLOR_ANNOUNCEMENTS
    return COLOR_NEWS


def _cache_filename(prefix: str, url: str) -> str:
    digest = hashlib.sha1(f"{prefix}|{url}".encode("utf-8")).hexdigest()
    return f"{prefix}_{digest}.img"


async def _fetch_image_bytes(
    client: httpx.AsyncClient,
    url: str,
    prefix: str,
    cache_dir: Path,
) -> bytes | None:
    if not url:
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / _cache_filename(prefix, url)
    if cache_path.is_file():
        try:
            return await asyncio.to_thread(cache_path.read_bytes)
        except OSError:
            pass

    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.content
        if data:
            await asyncio.to_thread(cache_path.write_bytes, data)
            return data
    except Exception as exc:
        logger.debug(f"[SilverUID·公告] 下载图片失败 {url}: {exc}")
    return None


async def _download_images_map(
    urls: Sequence[str],
    prefix: str,
    cache_dir: Path = NOTICE_CACHE_PATH,
) -> dict[str, bytes]:
    unique_urls = list(dict.fromkeys(u for u in urls if u))
    if not unique_urls:
        return {}

    headers = {
        "User-Agent": SILVER_HTTP_USER_AGENT,
        "Referer": f"{SILVER_WEB_BASE_URL}/",
    }
    sem = asyncio.Semaphore(6)

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
        async def _one(url: str) -> tuple[str, bytes | None]:
            async with sem:
                return url, await _fetch_image_bytes(client, url, prefix, cache_dir)

        results = await asyncio.gather(*(_one(u) for u in unique_urls))

    return {url: data for url, data in results if data}


def _rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, size[0], size[1]), radius=radius, fill=255)
    return mask


def _draw_card(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    *,
    radius: int = CARD_RADIUS,
    fill: tuple[int, int, int] = COLOR_PANEL,
) -> None:
    left, top, right, bottom = box
    draw.rounded_rectangle((left, top + 4, right, bottom + 4), radius=radius, fill=COLOR_SHADOW)
    draw.rounded_rectangle((left, top, right, bottom), radius=radius, fill=fill, outline=COLOR_DIVIDER, width=1)


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: FontType,
    max_width: int,
) -> list[str]:
    if not text:
        return []
    lines: list[str] = []
    for paragraph in text.splitlines():
        if not paragraph:
            continue
        current = ""
        for ch in paragraph:
            candidate = current + ch
            if draw.textlength(candidate, font=font) <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = ch
        if current:
            lines.append(current)
    return lines


def _draw_text_block(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: FontType,
    fill: tuple[int, int, int],
    max_width: int,
    *,
    line_gap: int = 8,
    max_lines: int | None = None,
) -> int:
    x, y = pos
    lines = _wrap_text(draw, text, font, max_width)
    if max_lines is not None and len(lines) > max_lines:
        trimmed = lines[:max_lines]
        last = trimmed[-1]
        while last and draw.textlength(last + "...", font=font) > max_width:
            last = last[:-1]
        trimmed[-1] = (last + "...") if last else "..."
        lines = trimmed

    ascent, descent = font.getmetrics() if isinstance(font, ImageFont.FreeTypeFont) else (24, 6)
    line_height = ascent + descent
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height + line_gap
    return y - line_gap if lines else pos[1]


def _make_qr_image(url: str, size: int = 156) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=6,
        border=2,
        image_factory=PilImage,
    )
    qr.add_data(url)
    qr.make(fit=True)
    pil_qr = qr.make_image(fill_color="black", back_color="white")
    raw = pil_qr.get_image().convert("RGB")
    return raw.resize((size, size), Image.Resampling.NEAREST)


def _open_fit_image(data: bytes | None, size: tuple[int, int]) -> Image.Image:
    if not data:
        return Image.new("RGB", size, COLOR_GRAY)
    try:
        with Image.open(BytesIO(data)) as img:
            return ImageOps.fit(img.convert("RGB"), size, method=Image.Resampling.LANCZOS)
    except Exception:
        return Image.new("RGB", size, COLOR_GRAY)


def _open_scaled_image(data: bytes | None, max_width: int) -> Image.Image:
    if not data:
        return Image.new("RGB", (max_width, 280), COLOR_GRAY)
    try:
        with Image.open(BytesIO(data)) as img:
            rgb = img.convert("RGB")
            if rgb.width > max_width:
                ratio = max_width / rgb.width
                new_h = max(1, int(rgb.height * ratio))
                return rgb.resize((max_width, new_h), Image.Resampling.LANCZOS)
            return rgb
    except Exception:
        return Image.new("RGB", (max_width, 280), COLOR_GRAY)


def _render_list_canvas(
    columns: dict[str, list[NoticeItem]],
    images_map: dict[str, bytes],
    prefix: str,
) -> Image.Image:
    title_font = core_font(40)
    sub_font = core_font(22)
    col_font = core_font(26)
    id_font = core_font(18)
    subject_font = core_font(22)
    meta_font = core_font(19)
    hint_font = core_font(22)

    column_names = [
        SilverNoticeCategory.NEWS.label,
        SilverNoticeCategory.EVENTS.label,
        SilverNoticeCategory.ANNOUNCEMENTS.label,
    ]
    max_rows = max(1, min(4, max((len(columns.get(name, [])) for name in column_names), default=1)))

    grid_width = WIDTH - PADDING * 2
    card_width = (grid_width - GRID_GAP * 2) // 3
    image_height = 148
    card_height = 282

    col_name_y = TITLE_BANNER_H + 24
    underline_top = col_name_y + 38
    underline_bottom = col_name_y + 44
    first_card_top = underline_bottom + 20

    cards_bottom = first_card_top + max_rows * card_height + (max_rows - 1) * GRID_GAP
    footer_top = cards_bottom + 28
    footer_height = 78
    canvas_height = footer_top + footer_height + PADDING

    canvas = Image.new("RGBA", (WIDTH, canvas_height), COLOR_BG)
    draw = ImageDraw.Draw(canvas)

    # 顶部深海银灰抬头
    draw.rectangle((0, 0, WIDTH, TITLE_BANNER_H), fill=COLOR_HEADER_BG)
    draw.rectangle((0, TITLE_BANNER_H - 4, WIDTH, TITLE_BANNER_H), fill=COLOR_HEADER_ACCENT)
    if ICON_PATH.is_file():
        try:
            with Image.open(ICON_PATH) as icon_raw:
                icon = icon_raw.convert("RGBA").resize((104, 104), Image.Resampling.LANCZOS)
                canvas.paste(icon, (PADDING, (TITLE_BANNER_H - 104) // 2), icon)
        except OSError:
            pass
    draw.text((PADDING + 128, 52), "白银之城 · 官方公告", font=title_font, fill=COLOR_WHITE)
    draw.text(
        (PADDING + 128, 108),
        "SILVER PALACE OFFICIAL NEWS & ANNOUNCEMENTS",
        font=sub_font,
        fill=COLOR_HEADER_SUB,
    )

    sample_id = 53
    for col_idx, col_name in enumerate(column_names):
        left = PADDING + col_idx * (card_width + GRID_GAP)
        draw.text((left, col_name_y), col_name, font=col_font, fill=COLOR_TITLE)
        draw.rounded_rectangle(
            (left, underline_top, left + 72, underline_bottom),
            radius=3,
            fill=_category_color(col_name),
        )

        items = columns.get(col_name, [])[:max_rows]
        if items and sample_id == 53:
            sample_id = items[0].id

        for row_idx, item in enumerate(items):
            top = first_card_top + row_idx * (card_height + GRID_GAP)
            right = left + card_width
            bottom = top + card_height

            _draw_card(draw, (left, top, right, bottom))

            preview = _open_fit_image(images_map.get(item.preview_url), (card_width, image_height))
            canvas.paste(preview, (left, top), _rounded_mask((card_width, image_height), CARD_RADIUS))

            # 左上角 ID 徽标
            id_text = f"#{item.id}"
            badge_w = max(72, int(draw.textlength(id_text, font=id_font)) + 26)
            draw.rounded_rectangle((left + 12, top + 12, left + 12 + badge_w, top + 44), radius=14, fill=COLOR_DARK)
            draw.text((left + 12 + badge_w // 2, top + 28), id_text, font=id_font, fill=COLOR_WHITE, anchor="mm")

            text_left = left + 16
            text_top = top + image_height + 14
            text_width = card_width - 32
            _draw_text_block(
                draw,
                (text_left, text_top),
                item.title,
                subject_font,
                COLOR_TITLE,
                text_width,
                line_gap=6,
                max_lines=3,
            )
            date_text = item.publish_date or format_show_time(item.show_time)
            draw.text((text_left, bottom - 34), date_text, font=meta_font, fill=COLOR_MUTED)

    _draw_card(draw, (PADDING, footer_top, WIDTH - PADDING, footer_top + footer_height), radius=18)
    draw.text(
        (PADDING + 24, footer_top + 25),
        f"发送 {prefix}公告 <ID> 查看详情（例：{prefix}公告 {sample_id}） · 群管可发 {prefix}订阅公告",
        font=hint_font,
        fill=COLOR_TEXT,
    )

    return canvas.convert("RGB")


def _start_detail_page(page_index: int) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    page = Image.new("RGB", (WIDTH, DETAIL_PAGE_LIMIT + 400), COLOR_BG)
    draw = ImageDraw.Draw(page)
    y = PADDING
    if page_index > 0:
        draw.text((PADDING, y), f"继续阅读 · 第 {page_index + 1} 页", font=core_font(22), fill=COLOR_MUTED)
        y += 42
    return page, draw, y


def _finish_page(pages: list[Image.Image], page: Image.Image, y: int) -> None:
    pages.append(page.crop((0, 0, WIDTH, min(page.height, y + PADDING))))


def _render_detail_pages(
    post: NoticeItem,
    blocks: list[tuple[str, str]],
    images_map: dict[str, bytes],
) -> list[Image.Image]:
    pill_font = core_font(22)
    title_font = core_font(36)
    meta_font = core_font(22)
    heading_font = core_font(30)
    subheading_font = core_font(27)
    body_font = core_font(26)

    content_width = WIDTH - PADDING * 2
    qr_size = 156
    qr_box_w = qr_size + 20
    qr_box_h = qr_size + 20
    qr_img = _make_qr_image(post.web_url, size=qr_size)

    pages: list[Image.Image] = []
    page, draw, y = _start_detail_page(0)

    # 右上角官网原文二维码
    qr_left = WIDTH - PADDING - qr_box_w
    qr_top = PADDING
    qr_bottom = qr_top + qr_box_h
    _draw_card(draw, (qr_left, qr_top, qr_left + qr_box_w, qr_bottom), radius=16)
    page.paste(qr_img, (qr_left + 10, qr_top + 10))

    # 左上角分类标签 + ID
    cat_label = post.category_label
    pill_w = int(draw.textlength(cat_label, font=pill_font)) + 32
    draw.rounded_rectangle((PADDING, y, PADDING + pill_w, y + 38), radius=12, fill=_category_color(cat_label))
    draw.text((PADDING + pill_w // 2, y + 19), cat_label, font=pill_font, fill=COLOR_WHITE, anchor="mm")
    draw.text((PADDING + pill_w + 16, y + 7), f"ID #{post.id} · 白银之城官网", font=meta_font, fill=COLOR_MUTED)
    y += 54

    title_width = (qr_left - 24) - PADDING
    y = _draw_text_block(draw, (PADDING, y), post.title, title_font, COLOR_TITLE, title_width, line_gap=10)
    y += 18
    time_text = format_show_time(post.show_time, post.publish_date)
    draw.text((PADDING, y), f"发布时间：{time_text}", font=meta_font, fill=COLOR_MUTED)
    y += 36

    y = max(y, qr_bottom + 20)
    draw.line((PADDING, y, WIDTH - PADDING, y), fill=COLOR_DIVIDER, width=2)
    y += 28

    for kind, value in blocks:
        if kind in ("heading", "subheading", "text"):
            if kind == "heading":
                font = heading_font
                fill = COLOR_HEADING
                extra_before = 12
                extra_after = 10
            elif kind == "subheading":
                font = subheading_font
                fill = COLOR_TITLE
                extra_before = 8
                extra_after = 8
            else:
                font = body_font
                fill = COLOR_HEADING if value.startswith(("※", "◆", "◇", "▸")) else COLOR_TEXT
                extra_before = 0
                extra_after = 8

            y += extra_before
            lines = _wrap_text(draw, value, font, content_width)
            ascent, descent = font.getmetrics() if isinstance(font, ImageFont.FreeTypeFont) else (26, 6)
            line_h = ascent + descent
            for line in lines:
                if y + line_h + PADDING > DETAIL_PAGE_LIMIT:
                    _finish_page(pages, page, y)
                    page, draw, y = _start_detail_page(len(pages))
                draw.text((PADDING, y), line, font=font, fill=fill)
                y += line_h + 10
            y += extra_after
            continue

        # 图片块（超长图自动分页裁剪）
        img = _open_scaled_image(images_map.get(value), content_width)
        img_x = (WIDTH - img.width) // 2
        crop_top = 0
        while crop_top < img.height:
            remain = DETAIL_PAGE_LIMIT - y - PADDING
            if remain < 220:
                _finish_page(pages, page, y)
                page, draw, y = _start_detail_page(len(pages))
                remain = DETAIL_PAGE_LIMIT - y - PADDING
            crop_h = min(remain, img.height - crop_top)
            part = img.crop((0, crop_top, img.width, crop_top + crop_h))
            page.paste(part, (img_x, y))
            y += crop_h + 18
            crop_top += crop_h
            if crop_top < img.height:
                _finish_page(pages, page, y)
                page, draw, y = _start_detail_page(len(pages))

    _finish_page(pages, page, y)
    return pages


async def draw_notice_list_img(
    columns: dict[str, list[NoticeItem]],
    *,
    cache_dir: Path = NOTICE_CACHE_PATH,
) -> bytes:
    urls = [item.preview_url for items in columns.values() for item in items[:4] if item.preview_url]
    images_map = await _download_images_map(urls, "preview", cache_dir=cache_dir)
    prefix = silver_prefix()
    canvas = await asyncio.to_thread(_render_list_canvas, columns, images_map, prefix)
    return await convert_img(canvas)


async def draw_notice_detail_img(
    post: NoticeItem,
    *,
    cache_dir: Path = NOTICE_CACHE_PATH,
) -> bytes | list[bytes]:
    blocks = extract_detail_blocks(post)
    img_urls = [val for kind, val in blocks if kind == "image"]
    images_map = await _download_images_map(img_urls, "detail", cache_dir=cache_dir)
    pages = await asyncio.to_thread(_render_detail_pages, post, blocks, images_map)
    converted = [await convert_img(page) for page in pages]
    return converted[0] if len(converted) == 1 else converted
