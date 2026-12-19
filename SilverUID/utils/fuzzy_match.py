"""基于拼音 + 字面相似度的"你可能想找"通用模糊匹配。

pypinyin / rapidfuzz 为可选依赖，未安装时自动降级到标准库 difflib。
"""

from __future__ import annotations

import difflib
from collections import Counter
from collections.abc import Iterable


def _import_pypinyin():
    try:
        from pypinyin import Style, lazy_pinyin  # type: ignore[import-not-found]

        return lazy_pinyin, Style
    except Exception:
        return None, None


def _import_rapidfuzz():
    try:
        from rapidfuzz import fuzz  # type: ignore[import-not-found]

        return fuzz
    except Exception:
        return None


_lazy_pinyin, _style = _import_pypinyin()
_HAS_PYPINYIN = _lazy_pinyin is not None and _style is not None

_rf_fuzz = _import_rapidfuzz()
_HAS_RAPIDFUZZ = _rf_fuzz is not None

_pinyin_cache: dict[str, str] = {}
_pinyin_token_cache: dict[str, str] = {}


def _to_pinyin(text: str) -> str:
    if text in _pinyin_cache:
        return _pinyin_cache[text]
    if _HAS_PYPINYIN and _lazy_pinyin is not None and _style is not None:
        result = "".join(_lazy_pinyin(text, style=_style.NORMAL)).lower()
    else:
        result = text.lower()
    _pinyin_cache[text] = result
    return result


def _to_pinyin_tokens(text: str) -> str:
    if text in _pinyin_token_cache:
        return _pinyin_token_cache[text]
    if _HAS_PYPINYIN and _lazy_pinyin is not None and _style is not None:
        result = " ".join(_lazy_pinyin(text, style=_style.NORMAL)).lower()
    else:
        result = text.lower()
    _pinyin_token_cache[text] = result
    return result


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if _HAS_RAPIDFUZZ and _rf_fuzz is not None:
        return float(_rf_fuzz.ratio(a, b)) / 100.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _reorder_ratio(query: str, name: str, query_py_sorted: str, name_py_sorted: str) -> float:
    if not _HAS_PYPINYIN:
        return _ratio(query_py_sorted, name_py_sorted)
    qt = _to_pinyin_tokens(query).split()
    nt = _to_pinyin_tokens(name).split()
    if not qt or not nt:
        return 0.0
    overlap = sum((Counter(qt) & Counter(nt)).values())
    return overlap / max(len(qt), len(nt))


def _score_pair(query_norm: str, query_py: str, query_py_sorted: str, name: str) -> float:
    n_lower = name.lower()
    n_py = _to_pinyin(name)
    n_py_sorted = "".join(sorted(n_py))

    score = max(
        _ratio(query_norm, n_lower),
        _ratio(query_py, n_py),
        _reorder_ratio(query_norm, name, query_py_sorted, n_py_sorted),
    )

    if query_py and n_py:
        short = min(len(query_py), len(n_py))
        long_ = max(len(query_py), len(n_py))
        if short >= 2:
            if query_py in n_py or n_py in query_py:
                score = max(score, 0.6 + 0.4 * short / long_)
            elif _HAS_RAPIDFUZZ and _rf_fuzz is not None and short >= 3:
                pr = float(_rf_fuzz.partial_ratio(query_py, n_py)) / 100.0
                if pr >= 0.85:
                    score = max(score, pr * (0.6 + 0.4 * short / long_))

    return score


def fuzzy_suggest(
    query: str,
    candidates: dict[str, list[str]],
    *,
    top_n: int = 3,
    min_score: float = 0.55,
) -> list[tuple[str, float]]:
    """对别名表 {规范名: [别名1, ...]} 做模糊匹配，返回按分数降序排列的建议。"""
    q = query.strip()
    if not q or not candidates:
        return []

    q_lower = q.lower()
    q_py = _to_pinyin(q)
    q_py_sorted = "".join(sorted(q_py))

    scores: dict[str, float] = {}
    for canonical, aliases in candidates.items():
        names: Iterable[str] = (canonical, *aliases)
        best = 0.0
        for name in names:
            s = _score_pair(q_lower, q_py, q_py_sorted, name)
            if s > best:
                best = s
                if best >= 0.99:
                    break
        if best >= min_score:
            scores[canonical] = best

    return sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:top_n]
