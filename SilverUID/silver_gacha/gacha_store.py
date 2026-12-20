from __future__ import annotations

import os
import json
import time
import shutil
from pathlib import Path
from datetime import datetime
from dataclasses import dataclass

from gsuid_core.logger import logger

from .gacha_model import (
    GACHA_SCHEMA_VERSION,
    StoredGachaData,
    ParsedImportPayload,
    get_pool_display_name,
)
from .merge_utils import sort_pool_ids, merge_pool_records
from ..utils.resource.RESOURCE_PATH import (
    PLAYER_PATH,
    GACHA_BACKUP_PATH,
    GACHA_UPLOAD_TMP_PATH,
)

MAX_BACKUPS_PER_UID = 10


@dataclass(frozen=True)
class ImportSummary:
    uid: str
    region: str
    added_by_pool: dict[str, int]
    total_by_pool: dict[str, int]
    total_added: int
    total_records: int
    has_new_gap: bool
    stored: StoredGachaData

    def format_message(self) -> str:
        lines = [
            f"UID [{self.uid}] 抽卡记录导入完成 ✅",
            f"本次新增 {self.total_added} 抽，累计保存 {self.total_records} 抽：",
        ]
        for pid in sort_pool_ids(list(self.total_by_pool.keys())):
            total = self.total_by_pool[pid]
            added = self.added_by_pool.get(pid, 0)
            if total == 0 and added == 0:
                continue
            pname = get_pool_display_name(pid, self.stored.pools.get(pid))
            lines.append(f"• {pname}：+{added} 抽（共 {total} 抽）")
        if self.has_new_gap:
            lines.append("注：检测到超过官方查询保留期的历史断层，已自动追加并标注。")
        return "\n".join(lines)


def get_player_gacha_path(uid: str, *, player_root: Path | None = None) -> Path:
    root = player_root or PLAYER_PATH
    return root / str(uid).strip() / "gacha_logs.json"


def _write_json_atomic(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def backup_gacha_file(
    uid: str,
    *,
    player_root: Path | None = None,
    backup_root: Path | None = None,
) -> Path | None:
    src = get_player_gacha_path(uid, player_root=player_root)
    if not src.is_file():
        return None
    broot = (backup_root or GACHA_BACKUP_PATH) / str(uid).strip()
    broot.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dst = broot / f"gacha_logs_{stamp}.json"
    shutil.copy2(src, dst)

    backups = sorted(broot.glob("gacha_logs_*.json"))
    if len(backups) > MAX_BACKUPS_PER_UID:
        for old in backups[: len(backups) - MAX_BACKUPS_PER_UID]:
            try:
                old.unlink()
            except OSError:
                pass
    return dst


def load_gacha_data(
    uid: str,
    *,
    player_root: Path | None = None,
) -> StoredGachaData | None:
    path = get_player_gacha_path(uid, player_root=player_root)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return StoredGachaData.model_validate(raw)
    except Exception as exc:
        logger.warning(f"[SilverUID·抽卡] 读取 {path} 失败: {exc}")
        return None


def save_gacha_data(
    data: StoredGachaData,
    *,
    player_root: Path | None = None,
) -> Path:
    path = get_player_gacha_path(data.role_id, player_root=player_root)
    data.updated_at = datetime.now().isoformat(timespec="seconds")
    _write_json_atomic(path, data.dump_export_dict())
    return path


def import_gacha_payload(
    uid: str,
    payload: ParsedImportPayload,
    *,
    require_uid_match: bool = True,
    player_root: Path | None = None,
    backup_root: Path | None = None,
) -> ImportSummary:
    target_uid = str(uid).strip()
    if not target_uid:
        raise ValueError("目标 UID 不能为空")

    if require_uid_match and payload.role_id and payload.role_id != target_uid:
        raise ValueError(
            f"文件中的 UID [{payload.role_id}] 与当前绑定 UID [{target_uid}] 不一致！"
            f"请先切换或绑定对应 UID 后再导入。"
        )

    existing = load_gacha_data(target_uid, player_root=player_root)
    if existing is not None:
        backup_gacha_file(target_uid, player_root=player_root, backup_root=backup_root)
    else:
        existing = StoredGachaData(
            schema=GACHA_SCHEMA_VERSION,
            role_id=target_uid,
            region=payload.region,
            updated_at="",
            pools={},
            history_gaps={},
        )

    if payload.region:
        existing.region = payload.region

    added_by_pool: dict[str, int] = {}
    has_new_gap = False

    for pid, incoming_rows in payload.pools.items():
        old_rows = existing.pools.get(pid, [])
        res = merge_pool_records(old_rows, incoming_rows)
        existing.pools[pid] = res.merged
        added_by_pool[pid] = res.added
        if res.has_gap and res.gap_marker:
            has_new_gap = True
            gaps = existing.history_gaps.setdefault(pid, [])
            if res.gap_marker not in gaps:
                gaps.append(res.gap_marker)

    save_gacha_data(existing, player_root=player_root)

    total_by_pool = {pid: len(rows) for pid, rows in existing.pools.items()}
    total_added = sum(added_by_pool.values())
    total_records = sum(total_by_pool.values())

    return ImportSummary(
        uid=target_uid,
        region=existing.region,
        added_by_pool=added_by_pool,
        total_by_pool=total_by_pool,
        total_added=total_added,
        total_records=total_records,
        has_new_gap=has_new_gap,
        stored=existing,
    )


def delete_gacha_data(
    uid: str,
    *,
    player_root: Path | None = None,
    backup_root: Path | None = None,
) -> bool:
    path = get_player_gacha_path(uid, player_root=player_root)
    if not path.is_file():
        return False
    backup_gacha_file(uid, player_root=player_root, backup_root=backup_root)
    path.unlink()
    return True


def export_gacha_bytes(
    uid: str,
    *,
    player_root: Path | None = None,
) -> bytes | None:
    data = load_gacha_data(uid, player_root=player_root)
    if data is None:
        return None
    text = json.dumps(data.dump_export_dict(), ensure_ascii=False, indent=2) + "\n"
    return text.encode("utf-8")


def get_gacha_summary_counts(
    uid: str,
    *,
    player_root: Path | None = None,
) -> tuple[int, int]:
    data = load_gacha_data(uid, player_root=player_root)
    if data is None:
        return 0, 0
    total = 0
    five_star = 0
    for rows in data.pools.values():
        total += len(rows)
        five_star += sum(1 for r in rows if r.is_five_star)
    return total, five_star


def cleanup_old_upload_tmp(
    tmp_dir: Path | None = None,
    *,
    max_age_seconds: int = 3600,
) -> int:
    directory = tmp_dir or GACHA_UPLOAD_TMP_PATH
    if not directory.is_dir():
        return 0
    now = time.time()
    removed = 0
    for file in directory.iterdir():
        if not file.is_file():
            continue
        try:
            if now - file.stat().st_mtime >= max_age_seconds:
                file.unlink()
                removed += 1
        except OSError:
            pass
    return removed
