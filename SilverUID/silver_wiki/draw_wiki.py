from __future__ import annotations

import asyncio
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from gsuid_core.utils.fonts.fonts import core_font
from gsuid_core.utils.image.convert import convert_img

from .wiki_store import WikiMotive, WikiCharacter
from ..utils.prefix import silver_prefix
from ..utils.resource.official_chars import (
    resolve_char_bust_path,
    resolve_char_head_path,
    resolve_char_avatar_path,
    resolve_motive_icon_path,
)

WIDTH = 1080
PADDING = 36
CARD_RADIUS = 18

COLOR_BG = (17, 21, 32)
COLOR_PANEL = (26, 32, 48)
COLOR_PANEL_INNER = (33, 41, 61)
COLOR_BORDER = (56, 68, 96)
COLOR_HEADER_BG = (22, 28, 43)

COLOR_TEXT_PRIMARY = (241, 245, 249)
COLOR_TEXT_SECONDARY = (182, 194, 214)
COLOR_TEXT_MUTED = (128, 142, 168)

COLOR_GOLD = (242, 198, 102)
COLOR_GOLD_BG = (82, 64, 26)
COLOR_PURPLE = (192, 132, 252)
COLOR_PURPLE_BG = (66, 44, 92)
COLOR_BLUE = (96, 165, 250)
COLOR_BLUE_BG = (34, 56, 92)
COLOR_SILVER = (203, 214, 232)

FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont


def _rarity_colors(rarity: int) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    if rarity >= 5:
        return COLOR_GOLD, COLOR_GOLD_BG
    if rarity == 4:
        return COLOR_PURPLE, COLOR_PURPLE_BG
    return COLOR_BLUE, COLOR_BLUE_BG


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: FontType) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])


def _truncate(draw: ImageDraw.ImageDraw, text: str, font: FontType, max_w: int) -> str:
    if _text_size(draw, text, font)[0] <= max_w:
        return text
    for i in range(len(text) - 1, 0, -1):
        cand = text[:i] + "…"
        if _text_size(draw, cand, font)[0] <= max_w:
            return cand
    return "…"


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: FontType,
    max_width: int,
    *,
    max_lines: int | None = None,
) -> list[str]:
    lines: list[str] = []
    paragraphs = (text or "").replace("\r\n", "\n").split("\n")
    for p_idx, para in enumerate(paragraphs):
        para = para.strip()
        if not para:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        cur = ""
        for ch in para:
            test = cur + ch
            if cur and _text_size(draw, test, font)[0] > max_width:
                lines.append(cur)
                cur = ch
                if max_lines and len(lines) >= max_lines:
                    lines[-1] = _truncate(draw, lines[-1] + "…", font, max_width)
                    return lines
            else:
                cur = test
        if cur:
            lines.append(cur)
            if max_lines and len(lines) >= max_lines:
                if p_idx < len(paragraphs) - 1:
                    lines[-1] = _truncate(draw, lines[-1] + "…", font, max_width)
                return lines
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: FontType,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    *,
    pad_x: int = 12,
    pad_y: int = 5,
) -> int:
    tw, th = _text_size(draw, text, font)
    w = tw + pad_x * 2
    h = th + pad_y * 2
    draw.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    draw.text((x + pad_x, y + pad_y - 1), text, fill=fg, font=font)
    return w


def _load_rounded_square_image(
    path: Path | None,
    size: int,
    *,
    bg_rgb: tuple[int, int, int],
    radius: int = 14,
) -> Image.Image | None:
    if path is None or not path.is_file():
        return None
    try:
        with Image.open(path) as raw:
            im = raw.convert("RGBA")
        # 居中裁切为正方形后缩放
        w, h = im.size
        if w != h:
            side = min(w, h)
            left = (w - side) // 2
            top = 0 if h > w else (h - side) // 2
            im = im.crop((left, top, left + side, top + side))
        im = im.resize((size, size), Image.Resampling.LANCZOS)

        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        bg = Image.new("RGBA", (size, size), (*bg_rgb, 255))
        canvas.paste(bg, (0, 0), mask)
        canvas.alpha_composite(im)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(canvas, (0, 0), mask)
        return out
    except Exception:
        return None


def _draw_compact_char_header(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    char: WikiCharacter,
    subtitle: str,
) -> int:
    header_h = 152
    draw.rectangle((0, 0, WIDTH, header_h), fill=COLOR_HEADER_BG)
    draw.line((0, header_h - 2, WIDTH, header_h - 2), fill=COLOR_BORDER, width=2)

    fg_r, bg_r = _rarity_colors(char.rarity)
    head_path = resolve_char_head_path(char.name) or resolve_char_avatar_path(char.name)
    av_size = 96
    ax, ay = PADDING, (header_h - av_size) // 2
    av = _load_rounded_square_image(head_path, av_size, bg_rgb=bg_r, radius=16)
    if av is not None:
        img.paste(av, (ax, ay), av)
        draw.rounded_rectangle((ax, ay, ax + av_size, ay + av_size), radius=16, outline=fg_r, width=2)
    else:
        draw.rounded_rectangle((ax, ay, ax + av_size, ay + av_size), radius=16, fill=bg_r, outline=fg_r, width=2)

    font_title = core_font(36)
    font_sub = core_font(20)
    font_pill = core_font(16)

    tx = ax + av_size + 22
    draw.text((tx, ay + 4), f"{char.name} · {subtitle}", fill=COLOR_TEXT_PRIMARY, font=font_title)

    py = ay + 56
    cx = tx
    stars = "★" * max(1, char.rarity)
    cx += _draw_pill(draw, cx, py, stars, font_pill, bg_r, fg_r) + 10
    if char.element:
        cx += _draw_pill(draw, cx, py, char.element, font_pill, (42, 56, 86), COLOR_SILVER) + 10
    if char.identity:
        cx += _draw_pill(draw, cx, py, char.identity, font_pill, (42, 56, 86), COLOR_SILVER) + 10
    if char.title:
        draw.text((cx + 4, py + 3), char.title, fill=COLOR_TEXT_MUTED, font=font_sub)

    return header_h


def _draw_footer(draw: ImageDraw.ImageDraw, total_h: int, text: str) -> None:
    font_small = core_font(15)
    fw, _ = _text_size(draw, text, font_small)
    draw.text(((WIDTH - fw) // 2, total_h - 38), text, fill=COLOR_TEXT_MUTED, font=font_small)


def _render_char_overview_sync(char: WikiCharacter) -> Image.Image:
    dummy = ImageDraw.Draw(Image.new("RGBA", (WIDTH, 100)))
    font_title = core_font(40)
    font_sec = core_font(24)
    font_name = core_font(20)
    font_body = core_font(17)
    font_small = core_font(15)
    font_pill = core_font(16)
    font_stat_val = core_font(24)

    card_w = WIDTH - PADDING * 2
    inner_w = card_w - 44

    # 预计算简介、技能速览、人格速览高度
    bio_lines = _wrap_text(dummy, char.bio or "暂无角色简介。", font_body, card_w - 280, max_lines=5)
    header_h = max(250, 145 + len(bio_lines) * 26 + 24)

    stats_h = 114 if char.stats else 0

    skill_blocks: list[tuple[str, str, list[str]]] = []
    for sk in char.skills:
        desc_src = sk.brief or sk.intro
        s_lines = _wrap_text(dummy, desc_src, font_body, inner_w - 24, max_lines=3)
        skill_blocks.append((sk.type, sk.name, s_lines))
    skills_card_h = (
        66 + sum(46 + max(1, len(ls)) * 25 + 14 for _, _, ls in skill_blocks) + 16
        if skill_blocks
        else 0
    )

    persona_blocks: list[tuple[int, str, list[str]]] = []
    for per in char.personas:
        p_lines = _wrap_text(dummy, per.description, font_body, inner_w - 24, max_lines=2)
        persona_blocks.append((per.point, per.name, p_lines))
    persona_card_h = (
        66 + sum(42 + max(1, len(ls)) * 25 + 12 for _, _, ls in persona_blocks) + 16
        if persona_blocks
        else 0
    )

    section_gap = 20
    footer_h = 56
    total_h = header_h + PADDING
    for h in (stats_h, skills_card_h, persona_card_h):
        if h > 0:
            total_h += h + section_gap
    total_h += footer_h

    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)

    # 顶部 Hero 区
    fg_r, bg_r = _rarity_colors(char.rarity)
    draw.rectangle((0, 0, WIDTH, header_h), fill=COLOR_HEADER_BG)
    draw.line((0, header_h - 2, WIDTH, header_h - 2), fill=COLOR_BORDER, width=2)

    bust_size = 204
    bx, by = PADDING, (header_h - bust_size) // 2
    bust_path = (
        resolve_char_bust_path(char.name)
        or resolve_char_head_path(char.name)
        or resolve_char_avatar_path(char.name)
    )
    bust_im = _load_rounded_square_image(bust_path, bust_size, bg_rgb=bg_r, radius=18)
    if bust_im is not None:
        img.paste(bust_im, (bx, by), bust_im)
        draw.rounded_rectangle((bx, by, bx + bust_size, by + bust_size), radius=18, outline=fg_r, width=2)
    else:
        draw.rounded_rectangle((bx, by, bx + bust_size, by + bust_size), radius=18, fill=bg_r, outline=fg_r, width=2)

    tx = bx + bust_size + 26
    draw.text((tx, by + 2), char.name, fill=COLOR_TEXT_PRIMARY, font=font_title)
    nw, _ = _text_size(draw, char.name, font_title)
    if char.title:
        draw.text((tx + nw + 16, by + 16), char.title, fill=COLOR_TEXT_MUTED, font=font_name)

    py = by + 58
    cx = tx
    cx += _draw_pill(draw, cx, py, "★" * max(1, char.rarity), font_pill, bg_r, fg_r) + 10
    if char.element:
        cx += _draw_pill(draw, cx, py, char.element, font_pill, (42, 56, 86), COLOR_SILVER) + 10
    if char.identity:
        cx += _draw_pill(draw, cx, py, char.identity, font_pill, (42, 56, 86), COLOR_SILVER) + 10

    bio_y = py + 44
    for line in bio_lines:
        draw.text((tx, bio_y), line, fill=COLOR_TEXT_SECONDARY, font=font_body)
        bio_y += 26

    cursor_y = header_h + PADDING

    # 基础属性卡片
    if char.stats:
        draw.rounded_rectangle(
            (PADDING, cursor_y, PADDING + card_w, cursor_y + stats_h),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        draw.text((PADDING + 22, cursor_y + 14), "基础属性", fill=COLOR_GOLD, font=font_small)
        n_stats = len(char.stats)
        gap = 12
        item_w = (inner_w - gap * max(0, n_stats - 1)) // max(1, n_stats)
        for idx, st in enumerate(char.stats):
            sx = PADDING + 22 + idx * (item_w + gap)
            sy = cursor_y + 42
            draw.rounded_rectangle(
                (sx, sy, sx + item_w, sy + 58),
                radius=10,
                fill=COLOR_PANEL_INNER,
            )
            draw.text((sx + 12, sy + 6), st.label, fill=COLOR_TEXT_MUTED, font=font_small)
            draw.text((sx + 12, sy + 27), st.value, fill=COLOR_TEXT_PRIMARY, font=font_stat_val)
        cursor_y += stats_h + section_gap

    # 技能速览卡片
    if skill_blocks:
        draw.rounded_rectangle(
            (PADDING, cursor_y, PADDING + card_w, cursor_y + skills_card_h),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        p = silver_prefix()
        draw.text((PADDING + 22, cursor_y + 18), "技能总览", fill=COLOR_TEXT_PRIMARY, font=font_sec)
        hint = f"发送 {p}{char.name}技能 查看完整倍率与说明"
        hw, _ = _text_size(draw, hint, font_small)
        draw.text((PADDING + card_w - 22 - hw, cursor_y + 24), hint, fill=COLOR_TEXT_MUTED, font=font_small)

        sy = cursor_y + 62
        for stype, sname, lines in skill_blocks:
            bh = 44 + max(1, len(lines)) * 25
            draw.rounded_rectangle(
                (PADDING + 22, sy, PADDING + card_w - 22, sy + bh),
                radius=12,
                fill=COLOR_PANEL_INNER,
            )
            pw = _draw_pill(draw, PADDING + 34, sy + 10, stype, font_small, (46, 60, 92), COLOR_SILVER, pad_x=10, pad_y=3)
            draw.text((PADDING + 44 + pw, sy + 9), sname, fill=COLOR_GOLD, font=font_name)
            ly = sy + 42
            for ln in lines:
                draw.text((PADDING + 34, ly), ln, fill=COLOR_TEXT_SECONDARY, font=font_body)
                ly += 25
            sy += bh + 12
        cursor_y += skills_card_h + section_gap

    # 人格/命座速览卡片
    if persona_blocks:
        draw.rounded_rectangle(
            (PADDING, cursor_y, PADDING + card_w, cursor_y + persona_card_h),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        p = silver_prefix()
        draw.text((PADDING + 22, cursor_y + 18), "人格 / 命座", fill=COLOR_TEXT_PRIMARY, font=font_sec)
        hint = f"发送 {p}{char.name}命座 查看完整详情"
        hw, _ = _text_size(draw, hint, font_small)
        draw.text((PADDING + card_w - 22 - hw, cursor_y + 24), hint, fill=COLOR_TEXT_MUTED, font=font_small)

        py_c = cursor_y + 62
        for point, pname, lines in persona_blocks:
            bh = 40 + max(1, len(lines)) * 25
            draw.rounded_rectangle(
                (PADDING + 22, py_c, PADDING + card_w - 22, py_c + bh),
                radius=12,
                fill=COLOR_PANEL_INNER,
            )
            pw = _draw_pill(draw, PADDING + 34, py_c + 9, f"{point}阶", font_small, bg_r, fg_r, pad_x=10, pad_y=3)
            draw.text((PADDING + 44 + pw, py_c + 8), pname, fill=COLOR_TEXT_PRIMARY, font=font_name)
            ly = py_c + 40
            for ln in lines:
                draw.text((PADDING + 34, ly), ln, fill=COLOR_TEXT_SECONDARY, font=font_body)
                ly += 25
            py_c += bh + 10

    _draw_footer(draw, total_h, "SilverUID · 图鉴数据源自开源社区 SilverPalaceWiki (GPL-3.0)")
    return img


def _render_char_skills_sync(char: WikiCharacter) -> Image.Image:
    dummy = ImageDraw.Draw(Image.new("RGBA", (WIDTH, 100)))
    font_name = core_font(22)
    font_body = core_font(18)
    font_small = core_font(15)

    card_w = WIDTH - PADDING * 2
    inner_w = card_w - 44

    blocks: list[tuple[str, str, list[str]]] = []
    for sk in char.skills:
        lines = _wrap_text(dummy, sk.intro or sk.brief or "暂无详细说明。", font_body, inner_w)
        blocks.append((sk.type, sk.name, lines))

    header_h = 152
    gap = 18
    body_h = sum(64 + max(1, len(ls)) * 27 + 20 for _, _, ls in blocks)
    if blocks:
        body_h += gap * (len(blocks) - 1)
    else:
        body_h = 120

    total_h = header_h + PADDING + body_h + PADDING + 52
    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)
    _draw_compact_char_header(img, draw, char, "技能详情")

    cy = header_h + PADDING
    for stype, sname, lines in blocks:
        ch = 64 + max(1, len(lines)) * 27 + 20
        draw.rounded_rectangle(
            (PADDING, cy, PADDING + card_w, cy + ch),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        pw = _draw_pill(draw, PADDING + 22, cy + 18, stype, font_small, (46, 60, 92), COLOR_SILVER)
        draw.text((PADDING + 34 + pw, cy + 16), sname, fill=COLOR_GOLD, font=font_name)
        draw.line((PADDING + 22, cy + 56, PADDING + card_w - 22, cy + 56), fill=COLOR_BORDER, width=1)

        ly = cy + 68
        for ln in lines:
            if ln:
                draw.text((PADDING + 22, ly), ln, fill=COLOR_TEXT_SECONDARY, font=font_body)
            ly += 27
        cy += ch + gap

    _draw_footer(draw, total_h, f"SilverUID · 发送 {silver_prefix()}{char.name}命座 查看 6 阶人格详情")
    return img


def _render_char_persona_sync(char: WikiCharacter) -> Image.Image:
    dummy = ImageDraw.Draw(Image.new("RGBA", (WIDTH, 100)))
    font_name = core_font(22)
    font_body = core_font(18)
    font_small = core_font(16)

    card_w = WIDTH - PADDING * 2
    inner_w = card_w - 44
    fg_r, bg_r = _rarity_colors(char.rarity)

    blocks: list[tuple[int, str, list[str]]] = []
    for per in char.personas:
        lines = _wrap_text(dummy, per.description or "暂无说明。", font_body, inner_w)
        blocks.append((per.point, per.name, lines))

    header_h = 152
    gap = 16
    body_h = sum(64 + max(1, len(ls)) * 28 + 18 for _, _, ls in blocks)
    if blocks:
        body_h += gap * (len(blocks) - 1)
    else:
        body_h = 120

    total_h = header_h + PADDING + body_h + PADDING + 52
    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)
    _draw_compact_char_header(img, draw, char, "人格 / 命座")

    cy = header_h + PADDING
    for point, pname, lines in blocks:
        ch = 64 + max(1, len(lines)) * 28 + 18
        draw.rounded_rectangle(
            (PADDING, cy, PADDING + card_w, cy + ch),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        pw = _draw_pill(draw, PADDING + 22, cy + 17, f"第 {point} 阶", font_small, bg_r, fg_r)
        draw.text((PADDING + 34 + pw, cy + 16), pname, fill=COLOR_TEXT_PRIMARY, font=font_name)
        draw.line((PADDING + 22, cy + 56, PADDING + card_w - 22, cy + 56), fill=COLOR_BORDER, width=1)

        ly = cy + 68
        for ln in lines:
            if ln:
                draw.text((PADDING + 22, ly), ln, fill=COLOR_TEXT_SECONDARY, font=font_body)
            ly += 28
        cy += ch + gap

    _draw_footer(draw, total_h, f"SilverUID · 发送 {silver_prefix()}{char.name}技能 查看完整技能说明")
    return img


def _render_motive_card_sync(motive: WikiMotive) -> Image.Image:
    dummy = ImageDraw.Draw(Image.new("RGBA", (WIDTH, 100)))
    font_title = core_font(36)
    font_sec = core_font(23)
    font_body = core_font(18)
    font_small = core_font(15)
    font_pill = core_font(16)
    font_stat_val = core_font(26)

    card_w = WIDTH - PADDING * 2
    inner_w = card_w - 44
    fg_r, bg_r = _rarity_colors(motive.rarity)

    # 选精炼 1 阶与满精（5 阶）展示；若只有 1 阶则展示全部
    eff_items = motive.effects
    if len(eff_items) >= 2:
        display_effs = [eff_items[0], eff_items[-1]]
    else:
        display_effs = list(eff_items)

    eff_blocks: list[tuple[int, list[str]]] = []
    for eff in display_effs:
        eff_blocks.append((eff.level, _wrap_text(dummy, eff.description, font_body, inner_w - 24)))

    story_lines = _wrap_text(dummy, motive.description or "暂无背景故事。", font_body, inner_w)

    header_h = 186
    stats_h = 114 if (motive.base_stats or motive.sub_stat_label) else 0
    eff_card_h = (
        66 + sum(44 + max(1, len(ls)) * 27 + 14 for _, ls in eff_blocks) + 16
        if eff_blocks
        else 0
    )
    story_card_h = 62 + max(1, len(story_lines)) * 27 + 20

    section_gap = 20
    footer_h = 56
    total_h = header_h + PADDING + story_card_h + section_gap + footer_h
    if stats_h:
        total_h += stats_h + section_gap
    if eff_card_h:
        total_h += eff_card_h + section_gap

    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)

    # 顶部
    draw.rectangle((0, 0, WIDTH, header_h), fill=COLOR_HEADER_BG)
    draw.line((0, header_h - 2, WIDTH, header_h - 2), fill=COLOR_BORDER, width=2)

    icon_size = 124
    ix, iy = PADDING, (header_h - icon_size) // 2
    icon_im = _load_rounded_square_image(
        resolve_motive_icon_path(motive.name),
        icon_size,
        bg_rgb=bg_r,
        radius=16,
    )
    if icon_im is not None:
        img.paste(icon_im, (ix, iy), icon_im)
        draw.rounded_rectangle((ix, iy, ix + icon_size, iy + icon_size), radius=16, outline=fg_r, width=2)
    else:
        draw.rounded_rectangle((ix, iy, ix + icon_size, iy + icon_size), radius=16, fill=bg_r, outline=fg_r, width=2)

    tx = ix + icon_size + 26
    draw.text((tx, iy + 12), motive.name, fill=COLOR_TEXT_PRIMARY, font=font_title)

    py = iy + 68
    cx = tx
    cx += _draw_pill(draw, cx, py, "★" * max(1, motive.rarity), font_pill, bg_r, fg_r) + 10
    cx += _draw_pill(draw, cx, py, "动机", font_pill, (42, 56, 86), COLOR_SILVER) + 10
    if motive.identity:
        _draw_pill(draw, cx, py, f"适配：{motive.identity}", font_pill, (42, 56, 86), COLOR_SILVER)

    cursor_y = header_h + PADDING

    # 属性区
    if stats_h:
        draw.rounded_rectangle(
            (PADDING, cursor_y, PADDING + card_w, cursor_y + stats_h),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        draw.text((PADDING + 22, cursor_y + 14), "属性面板", fill=COLOR_GOLD, font=font_small)
        stat_entries: list[tuple[str, str, tuple[int, int, int]]] = [
            (st.label, st.value, COLOR_TEXT_PRIMARY) for st in motive.base_stats
        ]
        if motive.sub_stat_label:
            stat_entries.append((motive.sub_stat_label, motive.sub_stat_value, fg_r))
        gap = 14
        item_w = (inner_w - gap * max(0, len(stat_entries) - 1)) // max(1, len(stat_entries))
        for idx, (lbl, val, col) in enumerate(stat_entries):
            sx = PADDING + 22 + idx * (item_w + gap)
            sy = cursor_y + 42
            draw.rounded_rectangle((sx, sy, sx + item_w, sy + 58), radius=10, fill=COLOR_PANEL_INNER)
            draw.text((sx + 14, sy + 6), lbl, fill=COLOR_TEXT_MUTED, font=font_small)
            draw.text((sx + 14, sy + 27), val, fill=col, font=font_stat_val)
        cursor_y += stats_h + section_gap

    # 精炼特效区
    if eff_card_h:
        draw.rounded_rectangle(
            (PADDING, cursor_y, PADDING + card_w, cursor_y + eff_card_h),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        title_str = f"动机特效 · {motive.effect_name}" if motive.effect_name else "动机特效"
        draw.text((PADDING + 22, cursor_y + 18), title_str, fill=COLOR_TEXT_PRIMARY, font=font_sec)

        ey = cursor_y + 62
        for lv, lines in eff_blocks:
            bh = 42 + max(1, len(lines)) * 27
            draw.rounded_rectangle(
                (PADDING + 22, ey, PADDING + card_w - 22, ey + bh),
                radius=12,
                fill=COLOR_PANEL_INNER,
            )
            _draw_pill(draw, PADDING + 34, ey + 9, f"精炼 {lv} 阶", font_small, bg_r, fg_r, pad_x=10, pad_y=3)
            ly = ey + 40
            for ln in lines:
                draw.text((PADDING + 34, ly), ln, fill=COLOR_TEXT_SECONDARY, font=font_body)
                ly += 27
            ey += bh + 12
        cursor_y += eff_card_h + section_gap

    # 背景故事
    draw.rounded_rectangle(
        (PADDING, cursor_y, PADDING + card_w, cursor_y + story_card_h),
        radius=CARD_RADIUS,
        fill=COLOR_PANEL,
        outline=COLOR_BORDER,
        width=1,
    )
    draw.text((PADDING + 22, cursor_y + 18), "动机故事", fill=COLOR_TEXT_PRIMARY, font=font_sec)
    ly = cursor_y + 58
    for ln in story_lines:
        if ln:
            draw.text((PADDING + 22, ly), ln, fill=COLOR_TEXT_SECONDARY, font=font_body)
        ly += 27

    _draw_footer(draw, total_h, "SilverUID · 图鉴数据源自开源社区 SilverPalaceWiki (GPL-3.0)")
    return img


def _render_char_list_sync(chars: list[WikiCharacter]) -> Image.Image:
    cols = 5
    gap = 16
    tile_h = 158
    card_w = WIDTH - PADDING * 2
    tile_w = (card_w - 44 - gap * (cols - 1)) // cols

    groups: list[tuple[str, int, list[WikiCharacter]]] = []
    for rarity, label in ((5, "5★ 角色"), (4, "4★ 角色")):
        bucket = [c for c in chars if c.rarity == rarity]
        if bucket:
            groups.append((label, rarity, bucket))
    others = [c for c in chars if c.rarity not in (4, 5)]
    if others:
        groups.append(("其他角色", 3, others))

    header_h = 112
    sec_gap = 20
    body_h = 0
    for _, _, bucket in groups:
        rows = (len(bucket) + cols - 1) // cols
        body_h += 64 + rows * tile_h + max(0, rows - 1) * gap + 24
    if groups:
        body_h += sec_gap * (len(groups) - 1)

    total_h = header_h + PADDING + max(160, body_h) + PADDING + 52
    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)

    font_title = core_font(34)
    font_sec = core_font(23)
    font_name = core_font(18)
    font_small = core_font(14)

    draw.rectangle((0, 0, WIDTH, header_h), fill=COLOR_HEADER_BG)
    draw.line((0, header_h - 2, WIDTH, header_h - 2), fill=COLOR_BORDER, width=2)
    draw.text((PADDING, 24), f"《白银之城》角色图鉴一览（共 {len(chars)} 名）", fill=COLOR_TEXT_PRIMARY, font=font_title)
    p = silver_prefix()
    draw.text(
        (PADDING, 72),
        f"发送 {p}<角色名>图鉴 / {p}<角色名>技能 / {p}<角色名>命座 查看详情",
        fill=COLOR_TEXT_MUTED,
        font=font_small,
    )

    cy = header_h + PADDING
    for label, rarity, bucket in groups:
        fg_r, bg_r = _rarity_colors(rarity)
        rows = (len(bucket) + cols - 1) // cols
        ch = 64 + rows * tile_h + max(0, rows - 1) * gap + 24
        draw.rounded_rectangle(
            (PADDING, cy, PADDING + card_w, cy + ch),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        draw.text((PADDING + 22, cy + 18), f"{label}（{len(bucket)}）", fill=fg_r, font=font_sec)

        gx = PADDING + 22
        gy = cy + 62
        for idx, ch_item in enumerate(bucket):
            r_i = idx // cols
            c_i = idx % cols
            tx = gx + c_i * (tile_w + gap)
            ty = gy + r_i * (tile_h + gap)
            draw.rounded_rectangle(
                (tx, ty, tx + tile_w, ty + tile_h),
                radius=12,
                fill=COLOR_PANEL_INNER,
                outline=fg_r if rarity >= 5 else COLOR_BORDER,
                width=2 if rarity >= 5 else 1,
            )
            av_size = 92
            ax = tx + (tile_w - av_size) // 2
            ay = ty + 10
            head_path = resolve_char_head_path(ch_item.name) or resolve_char_avatar_path(ch_item.name)
            av = _load_rounded_square_image(head_path, av_size, bg_rgb=bg_r, radius=12)
            if av is not None:
                img.paste(av, (ax, ay), av)
            else:
                draw.rounded_rectangle((ax, ay, ax + av_size, ay + av_size), radius=12, fill=bg_r)

            nm = _truncate(draw, ch_item.name, font_name, tile_w - 14)
            nw, _ = _text_size(draw, nm, font_name)
            draw.text((tx + (tile_w - nw) // 2, ty + 108), nm, fill=COLOR_TEXT_PRIMARY, font=font_name)

            meta = "·".join(x for x in (ch_item.element, ch_item.identity) if x)
            if meta:
                mt = _truncate(draw, meta, font_small, tile_w - 14)
                mw, _ = _text_size(draw, mt, font_small)
                draw.text((tx + (tile_w - mw) // 2, ty + 132), mt, fill=COLOR_TEXT_MUTED, font=font_small)

        cy += ch + sec_gap

    _draw_footer(draw, total_h, "SilverUID · 图鉴数据源自开源社区 SilverPalaceWiki (GPL-3.0)")
    return img


def _render_motive_list_sync(motives: list[WikiMotive]) -> Image.Image:
    cols = 5
    gap = 14
    tile_h = 146
    card_w = WIDTH - PADDING * 2
    tile_w = (card_w - 44 - gap * (cols - 1)) // cols

    groups: list[tuple[str, int, list[WikiMotive]]] = []
    for rarity, label in ((5, "5★ 动机"), (4, "4★ 动机"), (3, "3★ 动机")):
        bucket = [m for m in motives if m.rarity == rarity]
        if bucket:
            groups.append((label, rarity, bucket))

    header_h = 112
    sec_gap = 20
    body_h = 0
    for _, _, bucket in groups:
        rows = (len(bucket) + cols - 1) // cols
        body_h += 64 + rows * tile_h + max(0, rows - 1) * gap + 24
    if groups:
        body_h += sec_gap * (len(groups) - 1)

    total_h = header_h + PADDING + max(160, body_h) + PADDING + 52
    img = Image.new("RGBA", (WIDTH, total_h), COLOR_BG)
    draw = ImageDraw.Draw(img)

    font_title = core_font(34)
    font_sec = core_font(23)
    font_name = core_font(16)
    font_small = core_font(13)

    draw.rectangle((0, 0, WIDTH, header_h), fill=COLOR_HEADER_BG)
    draw.line((0, header_h - 2, WIDTH, header_h - 2), fill=COLOR_BORDER, width=2)
    draw.text((PADDING, 24), f"《白银之城》动机图鉴一览（共 {len(motives)} 把）", fill=COLOR_TEXT_PRIMARY, font=font_title)
    p = silver_prefix()
    draw.text(
        (PADDING, 72),
        f"发送 {p}<动机名>图鉴 / {p}<动机名>介绍 查看属性与精炼特效",
        fill=COLOR_TEXT_MUTED,
        font=core_font(15),
    )

    cy = header_h + PADDING
    for label, rarity, bucket in groups:
        fg_r, bg_r = _rarity_colors(rarity)
        rows = (len(bucket) + cols - 1) // cols
        ch = 64 + rows * tile_h + max(0, rows - 1) * gap + 24
        draw.rounded_rectangle(
            (PADDING, cy, PADDING + card_w, cy + ch),
            radius=CARD_RADIUS,
            fill=COLOR_PANEL,
            outline=COLOR_BORDER,
            width=1,
        )
        draw.text((PADDING + 22, cy + 18), f"{label}（{len(bucket)}）", fill=fg_r, font=font_sec)

        gx = PADDING + 22
        gy = cy + 62
        for idx, m_item in enumerate(bucket):
            r_i = idx // cols
            c_i = idx % cols
            tx = gx + c_i * (tile_w + gap)
            ty = gy + r_i * (tile_h + gap)
            draw.rounded_rectangle(
                (tx, ty, tx + tile_w, ty + tile_h),
                radius=12,
                fill=COLOR_PANEL_INNER,
                outline=fg_r if rarity >= 5 else COLOR_BORDER,
                width=2 if rarity >= 5 else 1,
            )
            ic_size = 84
            ix = tx + (tile_w - ic_size) // 2
            iy = ty + 8
            ic = _load_rounded_square_image(resolve_motive_icon_path(m_item.name), ic_size, bg_rgb=bg_r, radius=10)
            if ic is not None:
                img.paste(ic, (ix, iy), ic)
            else:
                draw.rounded_rectangle((ix, iy, ix + ic_size, iy + ic_size), radius=10, fill=bg_r)

            nm = _truncate(draw, m_item.name, font_name, tile_w - 12)
            nw, _ = _text_size(draw, nm, font_name)
            draw.text((tx + (tile_w - nw) // 2, ty + 98), nm, fill=COLOR_TEXT_PRIMARY, font=font_name)

            sub = m_item.sub_stat_label or m_item.identity
            if sub:
                st = _truncate(draw, sub, font_small, tile_w - 12)
                sw, _ = _text_size(draw, st, font_small)
                draw.text((tx + (tile_w - sw) // 2, ty + 121), st, fill=COLOR_TEXT_MUTED, font=font_small)

        cy += ch + sec_gap

    _draw_footer(draw, total_h, "SilverUID · 图鉴数据源自开源社区 SilverPalaceWiki (GPL-3.0)")
    return img


async def draw_char_overview_card(char: WikiCharacter) -> bytes:
    img = await asyncio.to_thread(_render_char_overview_sync, char)
    return await convert_img(img)


async def draw_char_skills_card(char: WikiCharacter) -> bytes:
    img = await asyncio.to_thread(_render_char_skills_sync, char)
    return await convert_img(img)


async def draw_char_persona_card(char: WikiCharacter) -> bytes:
    img = await asyncio.to_thread(_render_char_persona_sync, char)
    return await convert_img(img)


async def draw_motive_card(motive: WikiMotive) -> bytes:
    img = await asyncio.to_thread(_render_motive_card_sync, motive)
    return await convert_img(img)


async def draw_char_list_card(chars: list[WikiCharacter]) -> bytes:
    img = await asyncio.to_thread(_render_char_list_sync, chars)
    return await convert_img(img)


async def draw_motive_list_card(motives: list[WikiMotive]) -> bytes:
    img = await asyncio.to_thread(_render_motive_list_sync, motives)
    return await convert_img(img)
