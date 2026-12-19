from __future__ import annotations

import json
from pathlib import Path
from dataclasses import field, dataclass

from gsuid_core.logger import logger

from ..constants import (
    DEFAULT_SPECIAL_GUIDES,
    DEFAULT_GUIDE_PROVIDERS,
    DEFAULT_PROVIDER_ALIASES,
)
from .RESOURCE_PATH import META_GUIDE_META_PATH


@dataclass(frozen=True)
class ProviderInfo:
    dir_name: str
    display_name: str
    aliases: tuple[str, ...] = field(default_factory=tuple)
    homepage: str = ""
    priority: int = 100


class GuideMetaRegistry:
    """管理攻略提供方目录映射（目录名 <-> 展示名 <-> 别名）与专题攻略别名。"""

    def __init__(self, meta_path: Path | None = None):
        self._meta_path = meta_path or META_GUIDE_META_PATH
        self._providers: list[ProviderInfo] = []
        self._dir_to_display: dict[str, str] = {}
        self._display_to_dir: dict[str, str] = {}
        self._alias_to_display: dict[str, str] = {}
        self._special_guides: dict[str, list[str]] = {}
        self.reload()

    def reload(self) -> None:
        providers: list[ProviderInfo] = []
        special_guides: dict[str, list[str]] = {
            k: list(v) for k, v in DEFAULT_SPECIAL_GUIDES.items()
        }

        loaded_from_file = False
        if self._meta_path.is_file():
            try:
                raw = json.loads(self._meta_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    raw_providers = raw.get("providers")
                    if isinstance(raw_providers, list):
                        for item in raw_providers:
                            if not isinstance(item, dict):
                                continue
                            dir_name = str(item.get("dir", "")).strip()
                            display_name = str(item.get("name", "")).strip()
                            if not dir_name or not display_name:
                                continue
                            aliases = tuple(
                                str(a).strip()
                                for a in (item.get("aliases") or [])
                                if str(a).strip()
                            )
                            homepage = str(item.get("homepage", "")).strip()
                            try:
                                priority = int(item.get("priority", 100))
                            except (TypeError, ValueError):
                                priority = 100
                            providers.append(
                                ProviderInfo(
                                    dir_name=dir_name,
                                    display_name=display_name,
                                    aliases=aliases,
                                    homepage=homepage,
                                    priority=priority,
                                )
                            )
                        loaded_from_file = bool(providers)

                    raw_special = raw.get("special_guides")
                    if isinstance(raw_special, dict):
                        merged_special: dict[str, list[str]] = {}
                        for stem, aliases in raw_special.items():
                            stem_str = str(stem).strip()
                            if not stem_str:
                                continue
                            alias_list = [
                                str(a).strip() for a in (aliases or []) if str(a).strip()
                            ]
                            if stem_str not in alias_list:
                                alias_list.insert(0, stem_str)
                            merged_special[stem_str] = list(dict.fromkeys(alias_list))
                        if merged_special:
                            special_guides = merged_special
            except Exception as exc:
                logger.warning(f"[SilverUID] 解析 {self._meta_path} 失败，使用内置默认提供方配置: {exc}")

        if not loaded_from_file:
            for idx, (display_name, dir_name) in enumerate(DEFAULT_GUIDE_PROVIDERS.items(), start=1):
                providers.append(
                    ProviderInfo(
                        dir_name=dir_name,
                        display_name=display_name,
                        aliases=tuple(DEFAULT_PROVIDER_ALIASES.get(display_name, [])),
                        priority=idx * 10,
                    )
                )

        providers.sort(key=lambda p: (p.priority, p.display_name))
        self._providers = providers
        self._dir_to_display = {p.dir_name: p.display_name for p in providers}
        self._display_to_dir = {p.display_name: p.dir_name for p in providers}

        alias_map: dict[str, str] = {}
        for p in providers:
            for token in (p.display_name, p.dir_name, *p.aliases):
                alias_map[token.lower()] = p.display_name
        self._alias_to_display = alias_map
        self._special_guides = special_guides

    @property
    def providers(self) -> list[ProviderInfo]:
        return list(self._providers)

    @property
    def special_guides(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in self._special_guides.items()}

    def display_name_for_dir(self, dir_name: str) -> str:
        return self._dir_to_display.get(dir_name, dir_name)

    def candidate_dir_names(self, provider_name: str) -> list[str]:
        """返回一个展示名可能对应的物理子目录名（兼容英文目录名与中文自定义目录名）。"""
        canonical = self.canonical_provider_name(provider_name)
        dirs: list[str] = []
        mapped = self._display_to_dir.get(canonical)
        if mapped:
            dirs.append(mapped)
        if canonical not in dirs:
            dirs.append(canonical)
        if provider_name not in dirs:
            dirs.append(provider_name)
        return dirs

    def canonical_provider_name(self, name: str) -> str:
        key = name.strip().lower()
        if not key:
            return ""
        return self._alias_to_display.get(key, name.strip())

    def priority_of(self, display_name: str) -> tuple[int, str]:
        for p in self._providers:
            if p.display_name == display_name:
                return (p.priority, p.display_name)
        return (999, display_name)

    def resolve_special_guide(self, query: str) -> str | None:
        q = query.strip().lower()
        if not q:
            return None
        for stem, aliases in self._special_guides.items():
            if q == stem.lower() or any(q == a.lower() for a in aliases):
                return stem
        return None


GUIDE_META = GuideMetaRegistry()
