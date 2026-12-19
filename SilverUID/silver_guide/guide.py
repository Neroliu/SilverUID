from __future__ import annotations

import re
import asyncio
from io import BytesIO
from typing import Any
from pathlib import Path

from PIL import Image

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment

from ..utils.msgs import GuideMsg, send_silver_notify
from ..utils.constants import IMAGE_EXTS
from ..utils.msgs.buttons import guide_buttons
from ..utils.name_convert import CHARS
from ..utils.resource.guide_meta import GUIDE_META, GuideMetaRegistry
from ..silver_config.guide_config import get_excluded_providers
from ..silver_config.silver_config import SilverConfig
from ..utils.resource.RESOURCE_PATH import META_GUIDE_PATH, GUIDE_CUSTOM_PATH

JPG_MAX_DIMENSION = 65535


def _guide_sort_key(path: Path) -> tuple[str, int, int]:
    """多图排序：主图（厄什栗.jpg）在前，厄什栗-1 / 厄什栗-2 按序号升序跟在后面。"""
    match = re.fullmatch(r"(.+?)-(\d+)", path.stem)
    if match:
        return (match.group(1).lower(), 1, int(match.group(2)))
    return (path.stem.lower(), 0, 0)


def _is_provider_excluded(
    display_name: str,
    dir_names: list[str],
    excluded_providers: list[str],
    guide_meta: GuideMetaRegistry,
) -> bool:
    if not excluded_providers:
        return False
    canonical_display = guide_meta.canonical_provider_name(display_name).lower()
    lower_dirs = {d.lower() for d in dir_names}
    for raw_ex in excluded_providers:
        ex_clean = raw_ex.strip()
        if not ex_clean:
            continue
        ex_canonical = guide_meta.canonical_provider_name(ex_clean).lower()
        ex_lower = ex_clean.lower()
        if ex_canonical == canonical_display or ex_lower in lower_dirs:
            return True
        if ex_lower in canonical_display:
            return True
    return False


def discover_provider_dirs(
    guide_roots: tuple[Path, ...] = (META_GUIDE_PATH, GUIDE_CUSTOM_PATH),
    configured_providers: list[str] | None = None,
    excluded_providers: list[str] | None = None,
    guide_meta: GuideMetaRegistry = GUIDE_META,
) -> list[tuple[str, list[Path]]]:
    """按展示名归并远端与自定义目录，返回 [(display_name, [dir1, dir2, ...]), ...]。

    顺序规则：
    - 当 `configured_providers` 含 `all` 时，自动发现全部已存在目录（并按 guide_meta 优先级排序）。
    - 当显式指定提供方列表时，按配置顺序返回对应目录。
    - 同一作者下 `GUIDE_CUSTOM_PATH` 的目录排在后面但在收集同名文件时可覆盖远端旧图。
    """
    selected = configured_providers if configured_providers is not None else list(
        SilverConfig.get_config("SilverGuide").data
    )
    excluded = excluded_providers or []

    grouped: dict[str, list[Path]] = {}
    dir_names_by_display: dict[str, list[str]] = {}

    if "all" in selected:
        for root in guide_roots:
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
                display = guide_meta.display_name_for_dir(entry.name)
                grouped.setdefault(display, []).append(entry)
                dir_names_by_display.setdefault(display, []).append(entry.name)

        ordered_names = sorted(grouped.keys(), key=guide_meta.priority_of)
    else:
        ordered_names = []
        for raw_name in selected:
            display = guide_meta.canonical_provider_name(raw_name)
            if not display or display in grouped:
                continue
            dirs: list[Path] = []
            raw_dir_names: list[str] = []
            for cand_dir in guide_meta.candidate_dir_names(raw_name):
                for root in guide_roots:
                    path = root / cand_dir
                    if path.is_dir() and path not in dirs:
                        dirs.append(path)
                        raw_dir_names.append(cand_dir)
            if dirs:
                grouped[display] = dirs
                dir_names_by_display[display] = raw_dir_names
                ordered_names.append(display)

    result: list[tuple[str, list[Path]]] = []
    for display in ordered_names:
        if _is_provider_excluded(display, dir_names_by_display.get(display, []), excluded, guide_meta):
            continue
        result.append((display, grouped[display]))
    return result


def collect_guide_files(dirs: list[Path], target_name: str) -> list[Path]:
    """在指定作者目录下匹配 `<target_name>.<ext>` 与 `<target_name>-<N>.<ext>`。

    若远端目录与自定义目录同时存在同名 stem（如均含 `厄什栗`），后扫描的自定义目录优先生效。
    """
    pattern = re.compile(rf"^{re.escape(target_name)}(?:-\d+)?\.[^.]+$", re.IGNORECASE)
    by_stem: dict[str, Path] = {}
    for guide_dir in dirs:
        if not guide_dir.is_dir():
            continue
        for file in sorted(guide_dir.iterdir(), key=lambda p: p.name.lower()):
            if not file.is_file() or file.suffix.lower() not in IMAGE_EXTS:
                continue
            if not pattern.match(file.name):
                continue
            by_stem[file.stem.lower()] = file

    return sorted(by_stem.values(), key=_guide_sort_key)


def resize_for_jpg(img: Image.Image) -> Image.Image:
    width, height = img.size
    if width <= JPG_MAX_DIMENSION and height <= JPG_MAX_DIMENSION:
        return img
    scale = min(JPG_MAX_DIMENSION / width, JPG_MAX_DIMENSION / height)
    new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    logger.info(f"[SilverUID·攻略] 图片尺寸 {width}x{height} 超限，缩放至 {new_size[0]}x{new_size[1]}")
    return img.resize(new_size, Image.Resampling.LANCZOS)


def compress_image_to_jpg(img: Image.Image, max_size_mb: int) -> bytes:
    """将图片转为 JPG 格式；若超过 max_size_mb 则逐步降低质量压缩。"""
    max_size_bytes = max(1, max_size_mb) * 1024 * 1024
    img = resize_for_jpg(img)

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (18, 22, 32))
        background.paste(rgba, mask=rgba.split()[3])
        rgb_img = background
    elif img.mode != "RGB":
        rgb_img = img.convert("RGB")
    else:
        rgb_img = img

    buffer = BytesIO()
    rgb_img.save(buffer, format="JPEG", quality=95)
    result = buffer.getvalue()
    if len(result) <= max_size_bytes:
        return result

    for quality in range(90, 10, -5):
        buffer = BytesIO()
        rgb_img.save(buffer, format="JPEG", quality=quality)
        result = buffer.getvalue()
        if len(result) <= max_size_bytes:
            logger.debug(
                f"[SilverUID·攻略] 攻略图压缩至 quality={quality}, 大小={len(result) / 1024 / 1024:.2f}MB"
            )
            return result

    logger.warning(
        f"[SilverUID·攻略] 攻略图压至最低质量仍超过 {max_size_mb}MB（当前 {len(result) / 1024 / 1024:.2f}MB）"
    )
    return result


def _open_and_compress(path: Path, max_size_mb: int) -> bytes:
    with Image.open(path) as img:
        return compress_image_to_jpg(img, max_size_mb)


async def _encode_guide_image(path: Path, max_size_mb: int) -> Any | None:
    try:
        img_bytes = await asyncio.to_thread(_open_and_compress, path, max_size_mb)
        return MessageSegment.image(img_bytes)
    except Exception as exc:
        logger.warning(f"[SilverUID·攻略] 读取/转换攻略图失败 {path}: {exc}")
        return None


async def get_guide(bot: Bot, ev: Event, query: str) -> None:
    cleaned = query.strip()
    if not cleaned:
        return await send_silver_notify(bot, ev, GuideMsg.CHAR_NOT_FOUND.format(char_name=query))

    special_name = GUIDE_META.resolve_special_guide(cleaned)
    is_char = special_name is None
    if special_name is not None:
        target_name = special_name
    else:
        real_name = CHARS.name_of(cleaned)
        if not real_name:
            suggestions = CHARS.suggest(cleaned, top_n=3)
            if suggestions:
                return await send_silver_notify(
                    bot, ev, GuideMsg.not_found_with_suggestions(cleaned, suggestions)
                )
            return await send_silver_notify(bot, ev, GuideMsg.CHAR_NOT_FOUND.format(char_name=cleaned))
        target_name = real_name

    configured = list(SilverConfig.get_config("SilverGuide").data)
    max_size_mb = int(SilverConfig.get_config("SilverGuideMaxSize").data or 2)
    excluded = get_excluded_providers(ev.group_id)

    providers = discover_provider_dirs(
        configured_providers=configured,
        excluded_providers=excluded,
    )
    if not providers:
        return await send_silver_notify(bot, ev, GuideMsg.NO_PROVIDERS)

    logger.debug(f"[SilverUID·攻略] 开始查询【{target_name}】攻略，提供方={[p[0] for p in providers]}")

    parts: list[Any] = []
    matched_provider_count = 0
    for author, dirs in providers:
        files = collect_guide_files(dirs, target_name)
        if not files:
            continue
        author_imgs: list[Any] = []
        for file in files:
            seg = await _encode_guide_image(file, max_size_mb)
            if seg is not None:
                author_imgs.append(seg)
        if author_imgs:
            matched_provider_count += 1
            parts.append(f"攻略作者：{author}")
            parts.extend(author_imgs)

    if not parts:
        return await send_silver_notify(bot, ev, GuideMsg.EMPTY.format(name=target_name))

    # 仅命中单作者且仅单图（非 all 多作者模式或总计仅 1 张图）时，省掉文字头直接发图
    if matched_provider_count == 1 and len(parts) == 2 and "all" not in configured:
        final_parts = [parts[1]]
    else:
        final_parts = parts

    await bot.send_option(final_parts, guide_buttons(target_name, is_char=is_char))


def get_guide_stats(
    guide_roots: tuple[Path, ...] = (META_GUIDE_PATH, GUIDE_CUSTOM_PATH),
    guide_meta: GuideMetaRegistry = GUIDE_META,
) -> tuple[int, int]:
    """统计已发现的攻略提供方数量与去重后的攻略图片总数（用于状态面板）。"""
    providers = discover_provider_dirs(
        guide_roots=guide_roots,
        configured_providers=["all"],
        excluded_providers=[],
        guide_meta=guide_meta,
    )
    total_images = 0
    for _, dirs in providers:
        stems: set[str] = set()
        for guide_dir in dirs:
            if not guide_dir.is_dir():
                continue
            for file in guide_dir.iterdir():
                if file.is_file() and file.suffix.lower() in IMAGE_EXTS:
                    stems.add(file.stem.lower())
        total_images += len(stems)
    return len(providers), total_images


async def get_guide_overview(bot: Bot, ev: Event) -> None:
    configured = list(SilverConfig.get_config("SilverGuide").data)
    excluded = get_excluded_providers(ev.group_id)
    providers = discover_provider_dirs(
        configured_providers=configured,
        excluded_providers=excluded,
    )

    lines: list[str] = ["当前可用攻略提供方："]
    if not providers:
        lines.append("  （暂无已同步或本地放入的攻略提供方）")
    else:
        for author, dirs in providers:
            stems: set[str] = set()
            for d in dirs:
                if not d.is_dir():
                    continue
                for f in d.iterdir():
                    if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                        base_stem = re.sub(r"-\d+$", "", f.stem)
                        stems.add(base_stem)
            lines.append(f"  - {author}（已收录 {len(stems)} 项）")

    if excluded:
        lines.append(f"本群已排除：{'、'.join(excluded)}")

    lines.append(f"本地自定义攻略目录：{GUIDE_CUSTOM_PATH}")
    await send_silver_notify(bot, ev, "\n".join(lines), need_at=False)
