from __future__ import annotations

import json
from datetime import datetime
from dataclasses import dataclass

from pydantic import Field, BaseModel, ConfigDict

GACHA_SCHEMA_VERSION = "silveruid_gacha_v1"

POOL_DISPLAY_NAMES: dict[str, str] = {
    "2001": "限时剧目",
    "3001": "限时独白",
    "1001": "固定剧目",
    "1002": "特别剧目",
}

POOL_NAME_TO_ID: dict[str, str] = {
    "限时剧目": "2001",
    "限时角色": "2001",
    "角色池": "2001",
    "角色up": "2001",
    "限时独白": "3001",
    "限时动机": "3001",
    "武器池": "3001",
    "动机池": "3001",
    "固定剧目": "1001",
    "常驻池": "1001",
    "常驻": "1001",
    "特别剧目": "1002",
}

POOL_ORDER: tuple[str, ...] = ("2001", "3001", "1001", "1002")

# 白银之城官方 level 定义：
# 0=3★, 1=4★, 2=4★(UP), 3=5★(非UP/歪), 4=5★(UP)
LEVEL_THREE_STAR = 0
LEVEL_FOUR_STAR_NORMAL = 1
LEVEL_FOUR_STAR_UP = 2
LEVEL_FIVE_STAR_OFF = 3
LEVEL_FIVE_STAR_UP = 4

# 抽卡保底参考上限（用于卡片进度条展示，当前按常规 80 抽小保底可视化）
POOL_PITY_CAP: dict[str, int] = {
    "2001": 80,
    "3001": 80,
    "1001": 80,
    "1002": 80,
}

REGION_LABELS: dict[str, str] = {
    "cn": "国服",
    "asia": "国际服",
    "global": "国际服",
}


def get_pool_display_name(pool_id: str, records: list[GachaRecord] | None = None) -> str:
    if records:
        for r in records:
            if r.pool_type_name.strip():
                return r.pool_type_name.strip()
    return POOL_DISPLAY_NAMES.get(pool_id, f"卡池 {pool_id}")


def get_region_label(region: str) -> str:
    return REGION_LABELS.get(region.strip().lower(), region.strip() or "未知服")


def resolve_pool_id_from_query(query: str) -> str | None:
    cleaned = query.strip().lower()
    if not cleaned:
        return None
    if cleaned in POOL_DISPLAY_NAMES:
        return cleaned
    for name, pid in POOL_NAME_TO_ID.items():
        if name.lower() == cleaned or cleaned in name.lower():
            return pid
    return None


class GachaRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pool_type_name: str = ""
    item_name: str = ""
    item_type_name: str = ""
    date: str = ""
    level: int = 0

    @property
    def star(self) -> int:
        if self.level in (LEVEL_FIVE_STAR_OFF, LEVEL_FIVE_STAR_UP):
            return 5
        if self.level in (LEVEL_FOUR_STAR_NORMAL, LEVEL_FOUR_STAR_UP):
            return 4
        return 3

    @property
    def is_five_star(self) -> bool:
        return self.level in (LEVEL_FIVE_STAR_OFF, LEVEL_FIVE_STAR_UP)

    @property
    def is_four_star(self) -> bool:
        return self.level in (LEVEL_FOUR_STAR_NORMAL, LEVEL_FOUR_STAR_UP)

    @property
    def is_up(self) -> bool:
        return self.level in (LEVEL_FOUR_STAR_UP, LEVEL_FIVE_STAR_UP)

    def fingerprint(self) -> tuple[str, str, str, str, int]:
        return (
            self.pool_type_name.strip(),
            self.item_name.strip(),
            self.item_type_name.strip(),
            self.date.strip(),
            int(self.level),
        )


class StoredGachaData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: str = Field(default=GACHA_SCHEMA_VERSION, alias="schema")
    role_id: str = ""
    region: str = ""
    updated_at: str = ""
    pools: dict[str, list[GachaRecord]] = Field(default_factory=dict)
    history_gaps: dict[str, list[str]] = Field(default_factory=dict)

    def dump_export_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema_version or GACHA_SCHEMA_VERSION,
            "role_id": self.role_id,
            "region": self.region,
            "updated_at": self.updated_at or datetime.now().isoformat(timespec="seconds"),
            "pools": {
                pid: [r.model_dump() for r in rows]
                for pid, rows in self.pools.items()
            },
            "history_gaps": self.history_gaps,
        }


@dataclass(frozen=True)
class ParsedImportPayload:
    role_id: str
    region: str
    pools: dict[str, list[GachaRecord]]
    source_format: str


def _parse_record_list(raw_rows: object) -> list[GachaRecord]:
    if not isinstance(raw_rows, list):
        return []
    out: list[GachaRecord] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            continue
        if "item_name" not in item or "date" not in item:
            continue
        rec = GachaRecord.model_validate(item)
        if rec.item_name.strip() and rec.date.strip():
            out.append(rec)
    return out


def _infer_pool_id_from_name(pool_name: str) -> str:
    cleaned = pool_name.strip()
    if cleaned in POOL_NAME_TO_ID:
        return POOL_NAME_TO_ID[cleaned]
    for pid, name in POOL_DISPLAY_NAMES.items():
        if name == cleaned:
            return pid
    return cleaned or "unknown"


def parse_gacha_import_bytes(raw_bytes: bytes) -> ParsedImportPayload:
    """解析抽卡 JSON（支持 silveruid_gacha_v1 多池格式、单池 pool_*.json 格式）。"""
    try:
        data = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON 格式无效: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("抽卡文件根节点必须为 JSON 对象（不支持无 UID 标识的裸数组）")

    # 1. SilverUID 标准多池格式：{"schema": "silveruid_gacha_v1", "role_id": ..., "pools": {"2001": [...]}}
    if isinstance(data.get("pools"), dict):
        role_id = str(data.get("role_id") or "").strip()
        region = str(data.get("region") or "").strip().lower()
        pools: dict[str, list[GachaRecord]] = {}
        for pid, raw_rows in data["pools"].items():
            pid_str = str(pid).strip()
            if not pid_str:
                continue
            rows = _parse_record_list(raw_rows)
            pools[pid_str] = rows
        return ParsedImportPayload(
            role_id=role_id,
            region=region,
            pools=pools,
            source_format=str(data.get("schema") or GACHA_SCHEMA_VERSION),
        )

    # 2. 兼容本地实测单池抓包格式：{"pool_id": "2001", "role_id": "...", "region": "cn", "rows": [...]}
    if "rows" in data and isinstance(data.get("rows"), list):
        role_id = str(data.get("role_id") or "").strip()
        region = str(data.get("region") or "").strip().lower()
        rows = _parse_record_list(data["rows"])
        pool_id = str(data.get("pool_id") or "").strip()
        if not pool_id and rows:
            pool_id = _infer_pool_id_from_name(rows[0].pool_type_name)
        pool_id = pool_id or "unknown"
        return ParsedImportPayload(
            role_id=role_id,
            region=region,
            pools={pool_id: rows},
            source_format="single_pool_capture",
        )

    raise ValueError("无法识别的抽卡记录文件结构（缺少 pools 或 rows 字段）")


def looks_like_silver_gacha_json(raw_bytes: bytes) -> bool:
    """快速判断上传的 JSON 是否为白银之城抽卡记录文件（避免群聊误拦截无关 JSON）。"""
    try:
        data = json.loads(raw_bytes.decode("utf-8-sig"))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    if data.get("schema") == GACHA_SCHEMA_VERSION:
        return True
    if isinstance(data.get("pools"), dict) and "role_id" in data:
        return True
    if (
        isinstance(data.get("rows"), list)
        and "pool_id" in data
        and "role_id" in data
    ):
        return True
    return False
