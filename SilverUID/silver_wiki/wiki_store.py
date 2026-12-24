from __future__ import annotations

from pathlib import Path

from pydantic import Field, BaseModel, ConfigDict, ValidationError

from gsuid_core.logger import logger

from ..utils.fuzzy_match import fuzzy_suggest
from ..utils.name_convert import CHARS, MOTIVES
from ..utils.resource.RESOURCE_PATH import (
    META_WIKI_CHARS_PATH,
    META_WIKI_MOTIVES_PATH,
)


class WikiStat(BaseModel):
    model_config = ConfigDict(extra="ignore")
    key: str = ""
    label: str = ""
    value: str = ""


class WikiSkill(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str = ""
    name: str = ""
    brief: str = ""
    intro: str = ""


class WikiPersona(BaseModel):
    model_config = ConfigDict(extra="ignore")
    point: int = 0
    name: str = ""
    description: str = ""


class WikiCharacter(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int = 0
    key: str = ""
    name: str = ""
    title: str = ""
    aliases: list[str] = Field(default_factory=list)
    rarity: int = 4
    element: str = ""
    identity: str = ""
    bio: str = ""
    stats: list[WikiStat] = Field(default_factory=list)
    skills: list[WikiSkill] = Field(default_factory=list)
    personas: list[WikiPersona] = Field(default_factory=list)
    head_file: str = ""
    bust_file: str = ""


class WikiMotiveEffect(BaseModel):
    model_config = ConfigDict(extra="ignore")
    level: int = 1
    description: str = ""


class WikiMotive(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int = 0
    key: str = ""
    name: str = ""
    aliases: list[str] = Field(default_factory=list)
    rarity: int = 3
    identity: str = ""
    description: str = ""
    base_stats: list[WikiStat] = Field(default_factory=list)
    sub_stat_label: str = ""
    sub_stat_value: str = ""
    effect_name: str = ""
    effects: list[WikiMotiveEffect] = Field(default_factory=list)
    icon_file: str = ""


class _WikiCharsFile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    characters: dict[str, WikiCharacter] = Field(default_factory=dict)


class _WikiMotivesFile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    motives: dict[str, WikiMotive] = Field(default_factory=dict)


class WikiStore:
    """读取并索引 SilverMeta/wiki/ 下的角色与动机图鉴数据。"""

    def __init__(
        self,
        chars_path: Path = META_WIKI_CHARS_PATH,
        motives_path: Path = META_WIKI_MOTIVES_PATH,
    ) -> None:
        self._chars_path = chars_path
        self._motives_path = motives_path
        self._chars: dict[str, WikiCharacter] = {}
        self._char_lookup: dict[str, str] = {}
        self._motives: dict[str, WikiMotive] = {}
        self._motive_lookup: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self._chars = {}
        self._char_lookup = {}
        self._motives = {}
        self._motive_lookup = {}

        if self._chars_path.is_file():
            try:
                parsed = _WikiCharsFile.model_validate_json(
                    self._chars_path.read_text(encoding="utf-8")
                )
                self._chars = parsed.characters
                for name, ch in self._chars.items():
                    self._char_lookup[name.lower()] = name
                    for alias in ch.aliases:
                        a = alias.strip()
                        if a:
                            self._char_lookup.setdefault(a.lower(), name)
            except (ValidationError, OSError) as exc:
                logger.warning(f"[SilverUID·图鉴] 读取角色图鉴失败: {exc}")

        if self._motives_path.is_file():
            try:
                parsed_m = _WikiMotivesFile.model_validate_json(
                    self._motives_path.read_text(encoding="utf-8")
                )
                self._motives = parsed_m.motives
                for name, m in self._motives.items():
                    self._motive_lookup[name.lower()] = name
                    for alias in m.aliases:
                        a = alias.strip()
                        if a:
                            self._motive_lookup.setdefault(a.lower(), name)
            except (ValidationError, OSError) as exc:
                logger.warning(f"[SilverUID·图鉴] 读取动机图鉴失败: {exc}")

    @property
    def is_ready(self) -> bool:
        return bool(self._chars or self._motives)

    def char_count(self) -> int:
        return len(self._chars)

    def motive_count(self) -> int:
        return len(self._motives)

    def list_characters(self) -> list[WikiCharacter]:
        return sorted(
            self._chars.values(),
            key=lambda c: (-c.rarity, c.id, c.name),
        )

    def list_motives(self) -> list[WikiMotive]:
        return sorted(
            self._motives.values(),
            key=lambda m: (-m.rarity, m.id, m.name),
        )

    def find_character(self, query: str) -> WikiCharacter | None:
        cleaned = query.strip()
        if not cleaned:
            return None
        std = CHARS.name_of(cleaned)
        if std and std in self._chars:
            return self._chars[std]
        hit = self._char_lookup.get(cleaned.lower())
        if hit and hit in self._chars:
            return self._chars[hit]
        if len(cleaned) >= 2:
            q_lower = cleaned.lower()
            for name, ch in self._chars.items():
                if q_lower in name.lower():
                    return ch
        return None

    def find_motive(self, query: str) -> WikiMotive | None:
        cleaned = query.strip()
        if not cleaned:
            return None
        std = MOTIVES.name_of(cleaned)
        if std and std in self._motives:
            return self._motives[std]
        hit = self._motive_lookup.get(cleaned.lower())
        if hit and hit in self._motives:
            return self._motives[hit]
        # 兼容不带「之谜」后缀的简写查询
        if not cleaned.endswith("之谜"):
            with_suffix = f"{cleaned}之谜"
            if with_suffix in self._motives:
                return self._motives[with_suffix]
        if len(cleaned) >= 2:
            q_lower = cleaned.lower()
            for name, m in self._motives.items():
                if q_lower in name.lower():
                    return m
        return None

    def suggest_characters(self, query: str, *, top_n: int = 3) -> list[str]:
        alias_map = {name: [name, *ch.aliases] for name, ch in self._chars.items()}
        return [name for name, _ in fuzzy_suggest(query, alias_map, top_n=top_n)]

    def suggest_motives(self, query: str, *, top_n: int = 3) -> list[str]:
        alias_map = {name: [name, *m.aliases] for name, m in self._motives.items()}
        return [name for name, _ in fuzzy_suggest(query, alias_map, top_n=top_n)]

    def suggest_any(self, query: str, *, top_n: int = 4) -> list[str]:
        alias_map: dict[str, list[str]] = {}
        for name, ch in self._chars.items():
            alias_map[name] = [name, *ch.aliases]
        for name, m in self._motives.items():
            alias_map.setdefault(name, [name, *m.aliases])
        return [name for name, _ in fuzzy_suggest(query, alias_map, top_n=top_n)]


WIKI_STORE = WikiStore()
