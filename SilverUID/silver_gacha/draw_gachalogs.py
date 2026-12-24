from __future__ import annotations

import asyncio
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .gacha_model import StoredGachaData, get_region_label
from .merge_utils import PoolStats, FiveStarPull, sort_pool_ids, compute_pool_stats
from ..utils.prefix import silver_prefix
from ..silver_config.silver_config import SilverConfig
from ..utils.resource.RESOURCE_PATH import ICON_PATH
from ..utils.resource.official_chars import resolve_gacha_item_icon

WIDTH = 1080
PADDING = 36
CARD_RADIUS = 18
TILE_COLS = 5
TILE_GAP = 14
TILE_H = 92

# 深海银金主题（与白银之城气质统一）
COLOR_BG = (17, 21, 32)
COLOR_PANEL = (26, 32, 48)
COLOR_PANEL_INNER = (33, 41, 61)
COLOR_BORDER = (56, 68, 96)
COLOR_HEADER_BG = (22, 28, 43)
COLOR_ACCENT_SILVER = (203, 214, 232)
COLOR_ACCENT_GOLD = (242, 198, 102)
COLOR_TEXT_PRIMARY = (241, 245, 249)
COLOR_TEXT_SECONDARY = (166, 179, 202)
COLOR_TEXT_MUTED = (122, 136, 162)

COLOR_GREEN = (52, 211, 153)
COLOR_AMBER = (251, 191, 36)
COLOR_RED = (248, 113, 113)
COLOR_BLUE = (96, 165, 250)
COLOR_PURPLE = (192, 132, 252)

COLOR_BAR_BG = (42, 51, 74)
COLOR_UP_BG = (118, 86, 22)
COLOR_UP_TEXT = (253, 224, 132)
COLOR_OFF_BG = (112, 36, 52)
COLOR_OFF_TEXT = (254, 190, 202)

FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont


def mask_uid(uid: str, *, hide: bool) -> str:
    cleaned = uid.strip()
    if not hide or len(cleaned) <= 5:
        return cleaned
    return f"{cleaned[:3]}****{cleaned[-3:]}"


def _pity_color(pity: int, cap: int = 80) -> tuple[int, int, int]:
    ratio = pity / max(1, cap)
    if ratio <= 0.45:
        return COLOR_GREEN
    if ratio <= 0.78:
        return COLOR_AMBER
    return COLOR_RED


def _luck_verdict(avg_five: float, five_count: int) -> tuple[str, tuple[int, int, int]]:
    if five_count == 0:
        return "蓄力待发", COLOR_BLUE
    if avg_five <= 38:
        return "欧皇降临", COLOR_GREEN
    if avg_five <= 54:
        return "小欧怡情", COLOR_ACCENT_GOLD
    if avg_five <= 67:
        return "平平无奇", COLOR_ACCENT_SILVER
    return "非酋预警", COLOR_RED


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: FontType) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])


def _truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: FontType,
    max_width: int,
) -> str:
    if _text_size(draw, text, font)[0] <= max_width:
        return text
    ellipsis = "…"
    for end in range(len(text) - 1, 0, -1):
        cand = text[:end] + ellipsis
        if _text_size(draw, cand, font)[0] <= max_width:
            return cand
    return ellipsis


def _load_item_tile_icon(
    item_name: str,
    item_type_name: str,
    size: int,
    *,
    is_up: bool,
) -> tuple[Image.Image | None, bool]:
    """加载 5★ 抽卡格图标，返回 `(RGBA 图, 是否为圆形)`。

    - 透明背景角色方头 / 动机图标：渲染为圆角方形并衬上暖金/深蓝底板；
    - 官网圆形头像兜底：保持圆形裁切。
    """
    icon_path, is_circular = resolve_gacha_item_icon(item_name, item_type_name)
    if icon_path is None:
        return None, False
    try:
        with Image.open(icon_path) as raw:
            im = raw.convert("RGBA")
        im = im.resize((size, size), Image.Resampling.LANCZOS)
        if is_circular:
            mask = Image.new("L", (size, size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
            out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            out.paste(im, (0, 0), mask)
            return out, True

        # 圆角方底 + 透明背景角色方头或动机雕花图标
        bg_color = (72, 58, 30, 255) if is_up else (46, 54, 78, 255)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=10, fill=255)
        bg = Image.new("RGBA", (size, size), bg_color)
        canvas.paste(bg, (0, 0), mask)
        canvas.alpha_composite(im)
        final = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        final.paste(canvas, (0, 0), mask)
        return final, False
    except Exception:
        return None, False


def _draw_fallback_badge(
    img: Image.Image,
    x: int,
    y: int,
    size: int,
    item_name: str,
    is_up: bool,
    font: FontType,
) -> None:
    draw = ImageDraw.Draw(img)
    bg = (68, 55, 28) if is_up else (52, 42, 68)
    border = COLOR_ACCENT_GOLD if is_up else COLOR_PURPLE
    draw.ellipse((x, y, x + size, y + size), fill=bg, outline=border, width=2)
    ch = item_name.strip()[:1] or "★"
    tw, th = _text_size(draw, ch, font)
    draw.text(
        (x + (size - tw) // 2, y + (size - th) // 2 - 2),
        ch,
        fill=COLOR_TEXT_PRIMARY,
        font=font,
    )


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: FontType,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    *,
    pad_x: int = 10,
    pad_y: int = 4,
) -> int:
    tw, th = _text_size(draw, text, font)
    w = tw + pad_x * 2
    h = th + pad_y * 2
    draw.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    draw.text((x + pad_x, y + pad_y - 1), text, fill=fg, font=font)
    return w


def _measure_pool_card_height(stats: PoolStats) -> int:
    top_to_grid_h = 140
    if not stats.five_stars:
        body_h = 56
    else:
        rows = (len(stats.five_stars) + TILE_COLS - 1) // TILE_COLS
        body_h = rows * TILE_H + max(0, rows - 1) * TILE_GAP
    gap_note_h = 28 if stats.has_history_gap else 0
    return top_to_grid_h + body_h + gap_note_h + 24


def _draw_five_star_tile(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    pull: FiveStarPull,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    pity_cap: int,
    is_limited_pool: bool,
    font_name: FontType,
    font_small: FontType,
    font_badge: FontType,
    font_fallback: FontType,
) -> None:
    display_pulls = pull.up_pity_used if (is_limited_pool and pull.is_up) else pull.pity_used
    pity_col = _pity_color(display_pulls, pity_cap)
    border_col = COLOR_ACCENT_GOLD if pull.is_up else (74, 86, 118)
    draw.rounded_rectangle(
        (x, y, x + w, y + h),
        radius=12,
        fill=COLOR_PANEL_INNER,
        outline=border_col,
        width=2 if pull.is_up else 1,
    )

    avatar_size = 60
    ax = x + 10
    ay = y + (h - avatar_size) // 2
    avatar, is_circular = _load_item_tile_icon(
        pull.item_name,
        pull.item_type_name,
        avatar_size,
        is_up=pull.is_up,
    )
    if avatar is not None:
        img.paste(avatar, (ax, ay), avatar)
        if is_circular:
            draw.ellipse(
                (ax, ay, ax + avatar_size, ay + avatar_size),
                outline=border_col,
                width=2,
            )
        else:
            draw.rounded_rectangle(
                (ax, ay, ax + avatar_size, ay + avatar_size),
                radius=10,
                outline=border_col,
                width=2,
            )
    else:
        _draw_fallback_badge(img, ax, ay, avatar_size, pull.item_name, pull.is_up, font_fallback)

    tx = ax + avatar_size + 10
    max_tw = x + w - tx - 8
    name_text = _truncate_text(draw, pull.item_name, font_name, max_tw)
    draw.text((tx, y + 10), name_text, fill=COLOR_TEXT_PRIMARY, font=font_name)

    pity_label = f"{display_pulls}抽" + ("*" if pull.after_gap else "")
    draw.text((tx, y + 38), pity_label, fill=pity_col, font=font_badge)

    if is_limited_pool or pull.is_up:
        pw, _ = _text_size(draw, pity_label, font_badge)
        tag_x = tx + pw + 6
        if pull.is_up:
            _draw_pill(draw, tag_x, y + 37, "UP", font_small, COLOR_UP_BG, COLOR_UP_TEXT, pad_x=6, pad_y=2)
        else:
            _draw_pill(draw, tag_x, y + 37, "歪", font_small, COLOR_OFF_BG, COLOR_OFF_TEXT, pad_x=6, pad_y=2)

    short_date = pull.date[5:10] if len(pull.date) >= 10 else pull.date
    draw.text((tx, y + 66), short_date, fill=COLOR_TEXT_MUTED, font=font_small)


def _render_gacha_card_sync(
    data: StoredGachaData,
    *,
    pool_filter: str | None = None,
    hide_uid: bool = False,
) -> Image.Image:
    pool_ids = sort_pool_ids(list(data.pools.keys()))
    if pool_filter:
        pool_ids = [pid for pid in pool_ids if pid == pool_filter]

    pool_stats_list: list[PoolStats] = []
    for pid in pool_ids:
        rows = data.pools.get(pid, [])
        if not rows:
            continue
        pool_stats_list.append(
            compute_pool_stats(pid, rows, data.history_gaps.get(pid))
        )

    total_pulls = sum(s.total for s in pool_stats_list)
    total_five = sum(s.five_star_count for s in pool_stats_list)
    consumed_five = sum(sum(f.pity_used for f in s.five_stars) for s in pool_stats_list)
    overall_avg = (consumed_five / total_five) if total_five > 0 else 0.0

    limited_stats = [s for s in pool_stats_list if s.up_win_rate is not None]
    limited_five = sum(s.five_star_count for s in limited_stats)
    limited_up = sum(s.up_five_star_count for s in limited_stats)
    overall_up_rate = (limited_up / limited_five * 100.0) if limited_five > 0 else None

    header_h = 216
    footer_h = 56
    section_gap = 20
    body_h = sum(_measure_pool_card_height(s) for s in pool_stats_list)
    if pool_stats_list:
        body_h += section_gap * (len(pool_stats_list) - 1)
    else:
        body_h = 160

    total_h = header_h + PADDING + body_h + PADDING + footer_h
    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)

    # 字体
    font_title = core_font(34)
    font_sub = core_font(19)
    font_kpi_val = core_font(28)
    font_kpi_lbl = core_font(16)
    font_pool_title = core_font(26)
    font_pool_meta = core_font(17)
    font_tile_name = core_font(18)
    font_tile_badge = core_font(17)
    font_small = core_font(14)
    font_fallback = core_font(24)

    # 顶部横幅
    draw.rectangle((0, 0, WIDTH, header_h), fill=COLOR_HEADER_BG)
    draw.line((0, header_h - 2, WIDTH, header_h - 2), fill=COLOR_BORDER, width=2)

    # 左侧 Logo
    logo_size = 72
    lx, ly = PADDING, 26
    if Path(ICON_PATH).is_file():
        try:
            with Image.open(ICON_PATH) as icon_raw:
                icon = icon_raw.convert("RGBA").resize((logo_size, logo_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (logo_size, logo_size), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, logo_size, logo_size), radius=16, fill=255)
            img.paste(icon, (lx, ly), mask)
        except Exception:
            draw.rounded_rectangle((lx, ly, lx + logo_size, ly + logo_size), radius=16, fill=COLOR_PANEL_INNER)
    else:
        draw.rounded_rectangle((lx, ly, lx + logo_size, ly + logo_size), radius=16, fill=COLOR_PANEL_INNER)

    tx = lx + logo_size + 18
    draw.text((tx, ly + 2), "《白银之城》破幕抽卡记录", fill=COLOR_TEXT_PRIMARY, font=font_title)

    uid_display = mask_uid(data.role_id, hide=hide_uid)
    srv_label = get_region_label(data.region)
    sub_y = ly + 46
    draw.text((tx, sub_y), f"UID {uid_display}", fill=COLOR_ACCENT_SILVER, font=font_sub)
    uw, _ = _text_size(draw, f"UID {uid_display}", font_sub)
    pill_w = _draw_pill(
        draw,
        tx + uw + 12,
        sub_y - 2,
        srv_label,
        font_small,
        (44, 58, 90),
        COLOR_ACCENT_SILVER,
        pad_x=10,
        pad_y=4,
    )
    if data.updated_at:
        upd = data.updated_at.replace("T", " ")[:16]
        draw.text((tx + uw + 12 + pill_w + 14, sub_y + 2), f"更新于 {upd}", fill=COLOR_TEXT_MUTED, font=font_small)

    # 右上角欧非标签
    verdict_text, verdict_color = _luck_verdict(overall_avg, total_five)
    vw, vh = _text_size(draw, verdict_text, font_sub)
    vx = WIDTH - PADDING - vw - 28
    vy = 32
    draw.rounded_rectangle(
        (vx, vy, WIDTH - PADDING, vy + vh + 16),
        radius=12,
        fill=COLOR_PANEL_INNER,
        outline=verdict_color,
        width=2,
    )
    draw.text((vx + 14, vy + 7), verdict_text, fill=verdict_color, font=font_sub)

    # 顶部 4 个汇总 KPI 卡片
    kpi_y = 122
    kpi_h = 74
    kpi_gap = 16
    kpi_w = (WIDTH - PADDING * 2 - kpi_gap * 3) // 4
    kpis = [
        ("总破幕数", f"{total_pulls}", COLOR_TEXT_PRIMARY),
        ("5★ 总数", f"{total_five}", COLOR_ACCENT_GOLD),
        ("平均出金", f"{overall_avg:.1f} 抽" if total_five > 0 else "--", _pity_color(int(overall_avg)) if total_five > 0 else COLOR_TEXT_MUTED),
        ("限时 UP 占比", f"{overall_up_rate:.0f}%" if overall_up_rate is not None else "--", COLOR_GREEN if (overall_up_rate or 0) >= 50 else COLOR_RED if overall_up_rate is not None else COLOR_TEXT_MUTED),
    ]
    for idx, (label, value, col) in enumerate(kpis):
        kx = PADDING + idx * (kpi_w + kpi_gap)
        draw.rounded_rectangle(
            (kx, kpi_y, kx + kpi_w, kpi_y + kpi_h),
            radius=12,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        draw.text((kx + 16, kpi_y + 10), label, fill=COLOR_TEXT_MUTED, font=font_kpi_lbl)
        draw.text((kx + 16, kpi_y + 34), value, fill=col, font=font_kpi_val)

    # 卡池详情区域
    cursor_y = header_h + PADDING
    card_w = WIDTH - PADDING * 2

    if not pool_stats_list:
        draw.rounded_rectangle(
            (PADDING, cursor_y, PADDING + card_w, cursor_y + 140),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        msg = "当前筛选条件下暂无抽卡记录"
        mw, _ = _text_size(draw, msg, font_pool_title)
        draw.text(((WIDTH - mw) // 2, cursor_y + 52), msg, fill=COLOR_TEXT_SECONDARY, font=font_pool_title)
    else:
        for stats in pool_stats_list:
            ch = _measure_pool_card_height(stats)
            draw.rounded_rectangle(
                (PADDING, cursor_y, PADDING + card_w, cursor_y + ch),
                radius=CARD_RADIUS,
                fill=COLOR_PANEL,
                outline=COLOR_BORDER,
                width=1,
            )

            inner_x = PADDING + 22
            inner_w = card_w - 44

            # 卡池标题行
            draw.text((inner_x, cursor_y + 20), stats.pool_name, fill=COLOR_TEXT_PRIMARY, font=font_pool_title)
            pw, _ = _text_size(draw, stats.pool_name, font_pool_title)
            _draw_pill(
                draw,
                inner_x + pw + 12,
                cursor_y + 24,
                f"共 {stats.total} 抽",
                font_small,
                (44, 58, 90),
                COLOR_ACCENT_SILVER,
            )

            # 右侧汇总指标
            meta_parts = [
                f"5★ {stats.five_star_count}",
                f"4★ {stats.four_star_count}",
            ]
            if stats.five_star_count > 0:
                meta_parts.append(f"均金 {stats.avg_five_star:.1f}")
            if stats.up_five_star_count > 0:
                meta_parts.append(f"均UP {stats.avg_up_five_star:.1f}")
            if stats.up_win_rate is not None:
                meta_parts.append(f"UP率 {stats.up_win_rate:.0f}%")
            meta_text = "  |  ".join(meta_parts)
            mtw, _ = _text_size(draw, meta_text, font_pool_meta)
            draw.text(
                (PADDING + card_w - 22 - mtw, cursor_y + 26),
                meta_text,
                fill=COLOR_TEXT_SECONDARY,
                font=font_pool_meta,
            )

            # 副信息与保底进度条
            pity_y = cursor_y + 68
            pity_col = _pity_color(stats.current_pity, stats.pity_cap)
            if stats.uses_up_pity:
                pity_text = f"当前 UP 保底已垫 {stats.current_pity} / {stats.pity_cap} 抽"
                if stats.current_pity != stats.pulls_since_last_five:
                    pity_text += "（歪不重置保底）"
            else:
                pity_text = f"当前已垫 {stats.current_pity} / {stats.pity_cap} 抽"
            draw.text(
                (inner_x, pity_y),
                pity_text,
                fill=pity_col,
                font=font_pool_meta,
            )
            five_rate = (stats.five_star_count / stats.total * 100.0) if stats.total > 0 else 0.0
            rate_str = f"5★ 综合概率 {five_rate:.2f}%"
            rw, _ = _text_size(draw, rate_str, font_pool_meta)
            draw.text(
                (PADDING + card_w - 22 - rw, pity_y),
                rate_str,
                fill=COLOR_TEXT_MUTED,
                font=font_pool_meta,
            )

            bar_y = pity_y + 30
            bar_h = 12
            draw.rounded_rectangle(
                (inner_x, bar_y, inner_x + inner_w, bar_y + bar_h),
                radius=6,
                fill=COLOR_BAR_BG,
            )
            fill_ratio = min(1.0, stats.current_pity / max(1, stats.pity_cap))
            fill_w = max(12 if stats.current_pity > 0 else 0, int(inner_w * fill_ratio))
            if fill_w > 0:
                draw.rounded_rectangle(
                    (inner_x, bar_y, inner_x + fill_w, bar_y + bar_h),
                    radius=6,
                    fill=pity_col,
                )

            # 5★ 出货网格
            grid_y = bar_y + 30
            is_limited = stats.pool_id in ("2001", "3001") or stats.up_five_star_count > 0
            if not stats.five_stars:
                draw.rounded_rectangle(
                    (inner_x, grid_y, inner_x + inner_w, grid_y + 56),
                    radius=12,
                    fill=COLOR_PANEL_INNER,
                )
                empty_tip = f"本卡池暂未出现 5★，当前已垫 {stats.current_pity} 抽，祝下次十连双金！"
                etw, _ = _text_size(draw, empty_tip, font_pool_meta)
                draw.text(
                    (inner_x + (inner_w - etw) // 2, grid_y + 17),
                    empty_tip,
                    fill=COLOR_TEXT_MUTED,
                    font=font_pool_meta,
                )
            else:
                tile_w = (inner_w - TILE_GAP * (TILE_COLS - 1)) // TILE_COLS
                for idx, pull in enumerate(stats.five_stars):
                    row_i = idx // TILE_COLS
                    col_i = idx % TILE_COLS
                    tx_tile = inner_x + col_i * (tile_w + TILE_GAP)
                    ty_tile = grid_y + row_i * (TILE_H + TILE_GAP)
                    _draw_five_star_tile(
                        img,
                        draw,
                        pull,
                        tx_tile,
                        ty_tile,
                        tile_w,
                        TILE_H,
                        pity_cap=stats.pity_cap,
                        is_limited_pool=is_limited,
                        font_name=font_tile_name,
                        font_small=font_small,
                        font_badge=font_tile_badge,
                        font_fallback=font_fallback,
                    )

            if stats.has_history_gap:
                gap_y = cursor_y + ch - 30
                draw.text(
                    (inner_x, gap_y),
                    "* 存在超出官方保留期的历史断层，标有 * 的首金抽数仅供参考",
                    fill=COLOR_AMBER,
                    font=font_small,
                )

            cursor_y += ch + section_gap

    # 页脚
    p = silver_prefix()
    footer_text = f"SilverUID · 数据仅本地保存 · 发送 {p}抽卡帮助 更新抽卡记录"
    fw, _ = _text_size(draw, footer_text, font_small)
    draw.text(((WIDTH - fw) // 2, total_h - 38), footer_text, fill=COLOR_TEXT_MUTED, font=font_small)

    return img


async def draw_gacha_card(
    data: StoredGachaData,
    *,
    pool_filter: str | None = None,
    hide_uid: bool | None = None,
) -> bytes:
    if hide_uid is None:
        hide_uid = bool(SilverConfig.get_config("SilverGachaHideUid").data)
    img = await asyncio.to_thread(
        _render_gacha_card_sync,
        data,
        pool_filter=pool_filter,
        hide_uid=hide_uid,
    )
    return await convert_img(img)
