from __future__ import annotations

import os
import json
import threading
from pathlib import Path

from gsuid_core.logger import logger

from ..utils.resource.RESOURCE_PATH import ANN_DATA_PATH

_ANN_LOCK = threading.Lock()
MAX_STORED_ANN_IDS = 100


def get_ann_ids(data_path: Path | None = None) -> list[int]:
    path = data_path or ANN_DATA_PATH
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get("ids", []) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return []
        result: list[int] = []
        for item in items:
            try:
                result.append(int(item))
            except (TypeError, ValueError):
                continue
        return result
    except Exception as exc:
        logger.warning(f"[SilverUID·公告] 读取已推送公告记录失败 {path}: {exc}")
        return []


def set_ann_ids(ids: list[int], data_path: Path | None = None) -> bool:
    path = data_path or ANN_DATA_PATH
    normalized = sorted({int(i) for i in ids}, reverse=True)[:MAX_STORED_ANN_IDS]
    try:
        with _ANN_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(
                json.dumps({"ids": normalized}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, path)
        return True
    except Exception as exc:
        logger.warning(f"[SilverUID·公告] 保存已推送公告记录失败 {path}: {exc}")
        return False
