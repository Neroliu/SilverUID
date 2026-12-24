from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, RootModel, ConfigDict, ValidationError

from gsuid_core.logger import logger

from .fuzzy_match import fuzzy_suggest
from .resource.RESOURCE_PATH import (
    META_CHAR_PATH,
    META_MOTIVE_PATH,
    USER_CHAR_ALIAS_PATH,
    DEFAULT_CHAR_META_PATH,
    USER_MOTIVE_ALIAS_PATH,
)


class EntityMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = ""
    aliases: list[str] = []


class _MetaFile(RootModel[dict[str, EntityMeta]]):
    pass


class _UserAliasFile(RootModel[dict[str, list[str]]]):
    pass


class AliasRegistry:
    """角色 id <-> 国服标准名 <-> 别名 索引与用户态别名持久化。

    静态元数据优先读取远端同步的 `meta/char_meta.json`，不存在时回退到随插件附带的只读 `default_chars.json`。
    用户态别名独立保存在 `data/SilverUID/alias/char_alias.json`，与静态资源更新互不覆盖。
    """

    def __init__(
        self,
        meta_path: Path,
        fallback_meta_path: Path | None,
        user_alias_path: Path,
    ):
        self._meta_path = meta_path
        self._fallback_meta_path = fallback_meta_path
        self._user_alias_path = user_alias_path
        self._id_to_name: dict[str, str] = {}
        self._name_to_id: dict[str, str] = {}
        self._name_to_aliases: dict[str, list[str]] = {}
        self._exact_lookup: dict[str, str] = {}
        self.reload()

    def _active_meta_path(self) -> Path | None:
        if self._meta_path.is_file():
            return self._meta_path
        if self._fallback_meta_path and self._fallback_meta_path.is_file():
            return self._fallback_meta_path
        return None

    def reload(self) -> None:
        active_path = self._active_meta_path()
        if active_path is None:
            self._id_to_name = {}
            self._name_to_id = {}
            self._name_to_aliases = {}
            self._exact_lookup = {}
            return

        try:
            meta = _MetaFile.model_validate_json(active_path.read_text(encoding="utf-8")).root
        except (ValidationError, OSError) as exc:
            logger.warning(f"[SilverUID] 读取角色元数据 {active_path} 失败: {exc}")
            if active_path != self._fallback_meta_path and self._fallback_meta_path and self._fallback_meta_path.is_file():
                meta = _MetaFile.model_validate_json(
                    self._fallback_meta_path.read_text(encoding="utf-8")
                ).root
            else:
                meta = {}

        user = self._load_user().root

        id_to_name: dict[str, str] = {}
        name_to_id: dict[str, str] = {}
        name_to_aliases: dict[str, list[str]] = {}
        exact_lookup: dict[str, str] = {}

        for entity_id, entry in meta.items():
            std_name = entry.name.strip()
            if not std_name:
                continue
            id_to_name[entity_id] = std_name
            name_to_id.setdefault(std_name, entity_id)
            if std_name in name_to_aliases:
                continue

            seen: list[str] = []
            for alias in (std_name, *entry.aliases, *user.get(entity_id, [])):
                cleaned = alias.strip()
                if cleaned and cleaned not in seen:
                    seen.append(cleaned)
            name_to_aliases[std_name] = seen

            for alias in seen:
                exact_lookup.setdefault(alias.lower(), std_name)
            exact_lookup.setdefault(entity_id.lower(), std_name)

        self._id_to_name = id_to_name
        self._name_to_id = name_to_id
        self._name_to_aliases = name_to_aliases
        self._exact_lookup = exact_lookup

    # —— 查询 ——

    @property
    def all_names(self) -> list[str]:
        return list(self._name_to_aliases.keys())

    @property
    def alias_map(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in self._name_to_aliases.items()}

    def count(self) -> int:
        return len(self._name_to_aliases)

    def name_of(self, query: str | None) -> str | None:
        if not query:
            return None
        q = query.strip()
        if not q:
            return None
        q_lower = q.lower()

        # 1. 精确命中标准名 / 别名 / ID（不区分大小写）
        exact = self._exact_lookup.get(q_lower)
        if exact is not None:
            return exact

        # 2. 至少 2 个字符时允许标准名包含匹配（避免单字误命中）
        if len(q) >= 2:
            for std_name in self._name_to_aliases:
                if q_lower in std_name.lower():
                    return std_name

        return None

    def id_of(self, query: str | None) -> str | None:
        name = self.name_of(query)
        if not name:
            return None
        return self._name_to_id.get(name)

    def name_by_id(self, entity_id: str) -> str | None:
        return self._id_to_name.get(entity_id)

    def aliases_of(self, name: str) -> list[str]:
        return list(self._name_to_aliases.get(name, []))

    def suggest(self, query: str, *, top_n: int = 3) -> list[str]:
        return [name for name, _ in fuzzy_suggest(query, self._name_to_aliases, top_n=top_n)]

    # —— 用户态别名读写 ——

    def add_alias(self, entity_id: str, alias: str) -> None:
        cleaned = alias.strip()
        if not cleaned:
            return
        data = self._load_user()
        bucket = data.root.setdefault(entity_id, [])
        if cleaned not in bucket:
            bucket.append(cleaned)
        self._save_user(data)
        self.reload()

    def remove_alias(self, entity_id: str, alias: str) -> bool:
        """删除用户自定义别名；预置别名或不存在时返回 False。"""
        cleaned = alias.strip()
        data = self._load_user()
        user_aliases = data.root.get(entity_id, [])
        if cleaned not in user_aliases:
            return False
        user_aliases.remove(cleaned)
        if not user_aliases:
            data.root.pop(entity_id, None)
        self._save_user(data)
        self.reload()
        return True

    # —— 私有 IO ——

    def _load_user(self) -> _UserAliasFile:
        if not self._user_alias_path.is_file():
            return _UserAliasFile(root={})
        try:
            return _UserAliasFile.model_validate_json(
                self._user_alias_path.read_text(encoding="utf-8")
            )
        except (ValidationError, OSError) as exc:
            logger.warning(f"[SilverUID] {self._user_alias_path} 解析失败，已忽略用户态别名: {exc}")
            return _UserAliasFile(root={})

    def _save_user(self, model: _UserAliasFile) -> None:
        self._user_alias_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._user_alias_path.with_suffix(self._user_alias_path.suffix + ".tmp")
        tmp.write_text(model.model_dump_json(indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self._user_alias_path)


CHARS = AliasRegistry(META_CHAR_PATH, DEFAULT_CHAR_META_PATH, USER_CHAR_ALIAS_PATH)
MOTIVES = AliasRegistry(META_MOTIVE_PATH, None, USER_MOTIVE_ALIAS_PATH)


def reload_all() -> None:
    CHARS.reload()
    MOTIVES.reload()
