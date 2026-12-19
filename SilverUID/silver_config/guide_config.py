from __future__ import annotations

import os
import re
import json
import threading
from pathlib import Path

from gsuid_core.logger import logger

from ..utils.resource.RESOURCE_PATH import GUIDE_CONFIG_PATH

_GUIDE_LOCK = threading.Lock()


def load_guide_config(config_path: Path | None = None) -> dict[str, list[str]]:
    path = config_path or GUIDE_CONFIG_PATH
    if not path.exists():
        return {}

    try:
        content = path.read_text(encoding="utf-8").strip()
        if not content:
            return {}
        raw = json.loads(content)
        if not isinstance(raw, dict):
            return {}
        result: dict[str, list[str]] = {}
        for k, v in raw.items():
            if isinstance(v, list):
                result[str(k)] = [str(item).strip() for item in v if str(item).strip()]
        return result
    except Exception as exc:
        logger.warning(f"[SilverUID·配置] 加载分群攻略排除配置失败: {exc}")
        return {}


def save_guide_config(config: dict[str, list[str]], config_path: Path | None = None) -> bool:
    path = config_path or GUIDE_CONFIG_PATH
    try:
        with _GUIDE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        return True
    except Exception as exc:
        logger.warning(f"[SilverUID·配置] 保存分群攻略排除配置失败: {exc}")
        return False


def parse_provider_names(names: str) -> list[str]:
    """支持空格、中英文逗号、顿号分隔提供方名称。"""
    parts = re.split(r"[,，、\s]+", names.strip())
    return list(dict.fromkeys(p.strip() for p in parts if p.strip()))


def get_excluded_providers(group_id: str | int | None, config_path: Path | None = None) -> list[str]:
    if not group_id:
        return []
    config = load_guide_config(config_path)
    return list(config.get(str(group_id), []))
