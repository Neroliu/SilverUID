from __future__ import annotations

import os
import re
import json
import asyncio
import hashlib
from pathlib import Path
from collections import deque
from dataclasses import dataclass

import httpx

from gsuid_core.logger import logger

from ..constants import SILVER_WEB_BASE_URL, SILVER_HTTP_USER_AGENT
from ..name_convert import CHARS, MOTIVES
from .RESOURCE_PATH import (
    META_CHAR_BUST_PATH,
    META_CHAR_HEAD_PATH,
    META_CHAR_AVATAR_PATH,
    META_MOTIVE_ICON_PATH,
    OFFICIAL_CHARS_META_CACHE,
    OFFICIAL_AVATAR_CACHE_PATH,
)

OFFICIAL_ROLES_URL = f"{SILVER_WEB_BASE_URL}/zh-cn/roles"
_OFFICIAL_SYNC_LOCK = asyncio.Lock()


@dataclass(frozen=True)
class OfficialRoleInfo:
    role_id: int
    raw_name: str
    short_name: str
    avatar_key: str
    avatar_url: str


def split_official_name(raw_name: str) -> tuple[str, str]:
    cleaned = raw_name.strip()
    if "·" in cleaned:
        short = cleaned.split("·", 1)[0].strip()
        return (short or cleaned), cleaned
    return cleaned, cleaned


def _extract_js_refs(js_text: str) -> list[str]:
    return list(
        dict.fromkeys(
            re.findall(r'(?:from|import\()\s*["\']\./([^"\']+\.js)["\']', js_text)
        )
    )


def _extract_avatar_urls_from_chunk(js_text: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for m in re.finditer(
        r'new URL\("(char_avatar_(\d+)\.[^"]+\.(?:png|webp|jpg))",import\.meta\.url\)',
        js_text,
    ):
        mapping[f"char_avatar_{m.group(2)}.png"] = f"{SILVER_WEB_BASE_URL}/_nuxt/{m.group(1)}"
    if mapping:
        return mapping

    for m in re.finditer(
        r'["\'](/_nuxt/(char_avatar_(\d+)\.[^"\']+\.(?:png|webp|jpg)))["\']',
        js_text,
    ):
        mapping[f"char_avatar_{m.group(3)}.png"] = f"{SILVER_WEB_BASE_URL}{m.group(1)}"
    return mapping


def _find_pc_asset_chunk(data_js: str, asset_chunks: dict[str, str]) -> str | None:
    pc_var_match = re.search(
        r'"\.\./assets_pc/chars/char_avatar_\d+\.png"\s*:\s*([A-Za-z0-9_$]+)',
        data_js,
    )
    if pc_var_match:
        var_name = re.escape(pc_var_match.group(1))
        for m in re.finditer(
            r'import\{([^}]+)\}from"\./([^"]+\.js)"',
            data_js,
        ):
            imports_block, chunk_name = m.group(1), m.group(2)
            if chunk_name not in asset_chunks:
                continue
            if re.search(rf"(?:\bas\s+{var_name}\b|\b{var_name}\b)", imports_block):
                return chunk_name
    return next(iter(asset_chunks), None)


def parse_roles_from_chunks(
    data_js: str,
    asset_chunks: dict[str, str],
) -> list[OfficialRoleInfo]:
    chosen = _find_pc_asset_chunk(data_js, asset_chunks)
    avatar_map: dict[str, str] = {}
    if chosen and chosen in asset_chunks:
        avatar_map.update(_extract_avatar_urls_from_chunk(asset_chunks[chosen]))
    for chunk_name, chunk_js in asset_chunks.items():
        if chunk_name == chosen:
            continue
        for k, v in _extract_avatar_urls_from_chunk(chunk_js).items():
            avatar_map.setdefault(k, v)

    roles: list[OfficialRoleInfo] = []
    seen_ids: set[int] = set()
    for m in re.finditer(
        r'id:(\d+),name:"([^"]+)"[\s\S]{0,650}?avatar:[^(]+\("([^"]+)"\)',
        data_js,
    ):
        role_id = int(m.group(1))
        if role_id in seen_ids:
            continue
        seen_ids.add(role_id)
        raw_name = m.group(2).strip()
        avatar_key = m.group(3).strip()
        short_name, _ = split_official_name(raw_name)
        roles.append(
            OfficialRoleInfo(
                role_id=role_id,
                raw_name=raw_name,
                short_name=short_name,
                avatar_key=avatar_key,
                avatar_url=avatar_map.get(avatar_key, ""),
            )
        )
    return sorted(roles, key=lambda r: r.role_id)


async def fetch_official_roles(client: httpx.AsyncClient) -> list[OfficialRoleInfo]:
    html_resp = await client.get(OFFICIAL_ROLES_URL)
    html_resp.raise_for_status()
    html = html_resp.text

    entry_scripts = list(
        dict.fromkeys(
            m
            for m in re.findall(r"(/_nuxt/[A-Za-z0-9_.-]+\.js)", html)
            if "-legacy" not in m
        )
    )
    if not entry_scripts:
        raise RuntimeError("未在官网角色页找到 Nuxt 脚本")

    route_chunk: str | None = None
    entry_basenames = {s.rsplit("/", 1)[-1] for s in entry_scripts}
    for script_path in entry_scripts:
        resp = await client.get(f"{SILVER_WEB_BASE_URL}{script_path}")
        if resp.status_code != 200:
            continue
        m = re.search(
            r'path:"/zh-cn/roles".{0,240}?import\("\./([^"]+\.js)"\)',
            resp.text,
        )
        if m:
            route_chunk = m.group(1)
            break

    if not route_chunk:
        raise RuntimeError("未在官网入口脚本中找到 /zh-cn/roles 路由 chunk")

    visited: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(route_chunk, 0)])
    data_js = ""
    asset_chunks: dict[str, str] = {}

    while queue:
        chunk, depth = queue.popleft()
        if chunk in visited or depth > 3:
            continue
        visited.add(chunk)
        resp = await client.get(f"{SILVER_WEB_BASE_URL}/_nuxt/{chunk}")
        if resp.status_code != 200:
            continue
        js = resp.text

        if "char_avatar_" in js:
            if "name:" in js and "avatar:" in js and not data_js:
                data_js = js
            elif "new URL(" in js or "/_nuxt/char_avatar_" in js:
                asset_chunks[chunk] = js

        if depth < 3:
            for ref in _extract_js_refs(js):
                if ref not in visited and ref not in entry_basenames:
                    queue.append((ref, depth + 1))

    if not data_js:
        raise RuntimeError("未能发现官网角色数据 chunk")

    return parse_roles_from_chunks(data_js, asset_chunks)


def _write_json_atomic(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _write_bytes_if_changed(path: Path, data: bytes) -> bool:
    if path.is_file():
        old_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        new_hash = hashlib.sha256(data).hexdigest()
        if old_hash == new_hash:
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return True


def _canonical_name_for_official_role(role: OfficialRoleInfo) -> str:
    found = CHARS.name_of(role.short_name) or CHARS.name_of(role.raw_name)
    return found or role.short_name


async def sync_official_chars_cache(
    *,
    meta_cache_path: Path | None = None,
    avatar_cache_dir: Path | None = None,
    silent: bool = False,
) -> dict[str, object]:
    """从官网拉取角色名称与头像并缓存到 data/SilverUID/cache/official_chars/。"""
    target_meta = meta_cache_path or OFFICIAL_CHARS_META_CACHE
    target_avatar_dir = avatar_cache_dir or OFFICIAL_AVATAR_CACHE_PATH

    async with _OFFICIAL_SYNC_LOCK:
        headers = {
            "User-Agent": SILVER_HTTP_USER_AGENT,
            "Referer": f"{SILVER_WEB_BASE_URL}/",
        }
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                follow_redirects=True,
                headers=headers,
            ) as client:
                roles = await fetch_official_roles(client)
                if not roles:
                    return {
                        "success": False,
                        "roles": 0,
                        "avatars_updated": 0,
                        "message": "官网角色列表解析为空",
                    }

                records: dict[str, dict[str, object]] = {}
                handled_names: set[str] = set()
                avatars_updated = 0

                for role in roles:
                    std_name = _canonical_name_for_official_role(role)
                    if std_name in handled_names:
                        continue
                    handled_names.add(std_name)
                    records[std_name] = {
                        "official_id": role.role_id,
                        "name": std_name,
                        "official_name": role.raw_name,
                        "short_name": role.short_name,
                        "avatar_url": role.avatar_url,
                    }
                    if not role.avatar_url:
                        continue
                    try:
                        resp = await client.get(role.avatar_url)
                        if resp.status_code == 200 and resp.content:
                            changed = await asyncio.to_thread(
                                _write_bytes_if_changed,
                                target_avatar_dir / f"{std_name}.png",
                                resp.content,
                            )
                            if changed:
                                avatars_updated += 1
                    except Exception as exc:
                        logger.debug(f"[SilverUID] 下载官网头像 {std_name} 失败: {exc}")

                await asyncio.to_thread(_write_json_atomic, target_meta, records)
                msg = f"官网角色检查完成：共 {len(records)} 名角色，更新头像 {avatars_updated} 个"
                if not silent:
                    logger.info(f"[SilverUID] {msg}")
                return {
                    "success": True,
                    "roles": len(records),
                    "avatars_updated": avatars_updated,
                    "message": msg,
                }
        except Exception as exc:
            msg = f"官网角色检查失败: {exc}"
            if not silent:
                logger.warning(f"[SilverUID] {msg}")
            return {
                "success": False,
                "roles": 0,
                "avatars_updated": 0,
                "message": msg,
            }


def _find_image_in_dirs(candidates: list[str], dirs: tuple[Path, ...]) -> Path | None:
    for directory in dirs:
        if not directory.is_dir():
            continue
        for name in candidates:
            for ext in (".webp", ".png", ".jpg", ".jpeg"):
                path = directory / f"{name}{ext}"
                if path.is_file():
                    return path
    return None


def _char_name_candidates(item_name: str) -> list[str]:
    cleaned = item_name.strip()
    if not cleaned:
        return []
    candidates: list[str] = []
    std = CHARS.name_of(cleaned)
    if std:
        candidates.append(std)
    short, _ = split_official_name(cleaned)
    for cand in (cleaned, short):
        if cand and cand not in candidates:
            candidates.append(cand)
    return candidates


def resolve_char_head_path(item_name: str) -> Path | None:
    """查找 SilverMeta 中透明背景高清角色方头（来自 SilverPalaceWiki）。"""
    cands = _char_name_candidates(item_name)
    return _find_image_in_dirs(cands, (META_CHAR_HEAD_PATH,)) if cands else None


def resolve_char_bust_path(item_name: str) -> Path | None:
    """查找 SilverMeta 中透明背景角色半身卡图（来自 SilverPalaceWiki）。"""
    cands = _char_name_candidates(item_name)
    return _find_image_in_dirs(cands, (META_CHAR_BUST_PATH,)) if cands else None


def resolve_motive_icon_path(item_name: str) -> Path | None:
    """查找 SilverMeta 中动机（武器）雕花图标。"""
    cleaned = item_name.strip()
    if not cleaned:
        return None
    candidates: list[str] = []
    std = MOTIVES.name_of(cleaned)
    if std:
        candidates.append(std)
    if cleaned not in candidates:
        candidates.append(cleaned)
    return _find_image_in_dirs(candidates, (META_MOTIVE_ICON_PATH,))


def resolve_char_avatar_path(item_name: str) -> Path | None:
    """按优先级查找角色头像：SilverMeta 官网头像 > 官网运行时缓存。"""
    cands = _char_name_candidates(item_name)
    if not cands:
        return None
    return _find_image_in_dirs(cands, (META_CHAR_AVATAR_PATH, OFFICIAL_AVATAR_CACHE_PATH))


def resolve_gacha_item_icon(
    item_name: str,
    item_type_name: str = "",
) -> tuple[Path | None, bool]:
    """查找抽卡条目图标，返回 `(文件路径, 是否为官网圆形黑框头像)`。

    - 动机：优先加载 SilverMeta 动机雕花图标（方框）
    - 角色：优先加载 SilverMeta 透明背景高清方头，缺失时回退官网圆形头像
    """
    if item_type_name.strip() == "动机":
        motive_path = resolve_motive_icon_path(item_name)
        if motive_path is not None:
            return motive_path, False

    head_path = resolve_char_head_path(item_name)
    if head_path is not None:
        return head_path, False

    motive_fallback = resolve_motive_icon_path(item_name)
    if motive_fallback is not None:
        return motive_fallback, False

    return resolve_char_avatar_path(item_name), True
