from __future__ import annotations

from dataclasses import dataclass

from .gacha_model import (
    POOL_ORDER,
    POOL_PITY_CAP,
    GachaRecord,
    get_pool_display_name,
)


@dataclass(frozen=True)
class MergePoolResult:
    merged: list[GachaRecord]
    added: int
    has_gap: bool
    gap_marker: str | None


@dataclass(frozen=True)
class FiveStarPull:
    item_name: str
    item_type_name: str
    date: str
    level: int
    is_up: bool
    pity_used: int
    up_pity_used: int
    after_gap: bool


@dataclass(frozen=True)
class PoolStats:
    pool_id: str
    pool_name: str
    total: int
    current_pity: int
    pulls_since_last_five: int
    pity_cap: int
    uses_up_pity: bool
    five_star_count: int
    four_star_count: int
    three_star_count: int
    up_five_star_count: int
    off_five_star_count: int
    avg_five_star: float
    avg_up_five_star: float
    up_win_rate: float | None
    five_stars: list[FiveStarPull]
    has_history_gap: bool


def _is_contiguous_overlap(
    incoming_fps: list[tuple[str, str, str, str, int]],
    existing_fps: list[tuple[str, str, str, str, int]],
    overlap_len: int,
) -> bool:
    return incoming_fps[-overlap_len:] == existing_fps[:overlap_len]


def _find_anchor_overlap(
    incoming_fps: list[tuple[str, str, str, str, int]],
    existing_fps: list[tuple[str, str, str, str, int]],
) -> tuple[int, int] | None:
    """在 incoming 与 existing 之间定位最长连续重合段（反向时间序，newest-first）。

    返回 `(incoming_cut_index, existing_start_index)`，表示：
    merged = incoming[:incoming_cut_index] + existing[existing_start_index:]
    当 incoming 尾部与 existing 头部严格对齐时，优先命中最大重合长度，
    完整保留同秒十连内的重复 3★ 条目与先后顺序。
    """
    n_in = len(incoming_fps)
    n_ex = len(existing_fps)
    if n_in == 0 or n_ex == 0:
        return None

    # 1. 最常见增量刷新场景：incoming 尾部 == existing 头部
    max_k = min(n_in, n_ex)
    for k in range(max_k, 0, -1):
        if _is_contiguous_overlap(incoming_fps, existing_fps, k):
            return (n_in - k, 0)

    # 2. 兜底场景：incoming 是 existing 的子集（用户重复导入旧导出文件）
    if n_in <= n_ex:
        for start in range(0, n_ex - n_in + 1):
            if existing_fps[start : start + n_in] == incoming_fps:
                return (0, 0)

    # 3. 反向包含：existing 是 incoming 的子集（incoming 覆盖并扩展了全部历史）
    if n_ex <= n_in:
        for start in range(0, n_in - n_ex + 1):
            if incoming_fps[start : start + n_ex] == existing_fps:
                return (n_in, n_ex)

    # 4. 一般重叠：利用 LCS-Subarray 找最长公共连续子数组（长度 >= 2 防止单条 3★ 误匹配）
    # 针对单池通常 <= 2000 条，使用按指纹倒排索引，复杂度接近 O(N)
    pos_in_existing: dict[tuple[str, str, str, str, int], list[int]] = {}
    for j, fp in enumerate(existing_fps):
        pos_in_existing.setdefault(fp, []).append(j)

    best_len = 0
    best_i = -1
    best_j = -1

    for i, fp in enumerate(incoming_fps):
        candidates = pos_in_existing.get(fp)
        if not candidates:
            continue
        for j in candidates:
            # 只从连续段起点扩展
            if i > 0 and j > 0 and incoming_fps[i - 1] == existing_fps[j - 1]:
                continue
            length = 1
            while (
                i + length < n_in
                and j + length < n_ex
                and incoming_fps[i + length] == existing_fps[j + length]
            ):
                length += 1
            if length > best_len:
                best_len = length
                best_i = i
                best_j = j

    # 命中 >=2 条连续相同（含时间）或单条但日期完全唯一重叠
    if best_len >= 2:
        return (best_i, best_j)
    if best_len == 1:
        # 仅当该条时间戳在两边均为边界时间时才采信单条重叠
        if best_i == n_in - 1 and best_j == 0:
            return (best_i, best_j)
    return None


def merge_pool_records(
    existing: list[GachaRecord],
    incoming: list[GachaRecord],
) -> MergePoolResult:
    """合并同一卡池的新旧抽卡记录（两份列表均为官方 API 返回的倒序：最新在前、最旧在后）。"""
    if not incoming:
        return MergePoolResult(merged=list(existing), added=0, has_gap=False, gap_marker=None)
    if not existing:
        return MergePoolResult(merged=list(incoming), added=len(incoming), has_gap=False, gap_marker=None)

    in_fps = [r.fingerprint() for r in incoming]
    ex_fps = [r.fingerprint() for r in existing]

    # 完全相同直接跳过
    if in_fps == ex_fps:
        return MergePoolResult(merged=list(existing), added=0, has_gap=False, gap_marker=None)

    overlap = _find_anchor_overlap(in_fps, ex_fps)
    if overlap is not None:
        in_cut, ex_start = overlap
        merged = list(incoming[:in_cut]) + list(existing[ex_start:])
        added = max(0, len(merged) - len(existing))
        return MergePoolResult(merged=merged, added=added, has_gap=False, gap_marker=None)

    # 无任何重合：比较时间先后，保留完整数据并标记断层
    in_oldest = incoming[-1].date
    in_newest = incoming[0].date
    ex_newest = existing[0].date
    ex_oldest = existing[-1].date

    if in_oldest >= ex_newest:
        # incoming 全部晚于 existing：拼在头部，记录断层点
        merged = list(incoming) + list(existing)
        return MergePoolResult(
            merged=merged,
            added=len(incoming),
            has_gap=True,
            gap_marker=in_oldest,
        )
    if in_newest <= ex_oldest:
        # incoming 全部早于 existing（补录更早历史）：拼在尾部
        merged = list(existing) + list(incoming)
        return MergePoolResult(
            merged=merged,
            added=len(incoming),
            has_gap=True,
            gap_marker=ex_oldest,
        )

    # 极端乱序重叠兜底：按 (date, 相对位置) 稳定倒序去重（同秒保留最大频次）
    merged_rows = list(existing)
    existing_counts: dict[tuple[str, str, str, str, int], int] = {}
    for fp in ex_fps:
        existing_counts[fp] = existing_counts.get(fp, 0) + 1

    incoming_seen: dict[tuple[str, str, str, str, int], int] = {}
    extra_rows: list[GachaRecord] = []
    for rec, fp in zip(incoming, in_fps):
        incoming_seen[fp] = incoming_seen.get(fp, 0) + 1
        if incoming_seen[fp] > existing_counts.get(fp, 0):
            extra_rows.append(rec)

    if extra_rows:
        merged_rows = extra_rows + merged_rows
        merged_rows.sort(key=lambda r: r.date, reverse=True)
    return MergePoolResult(
        merged=merged_rows,
        added=len(extra_rows),
        has_gap=False,
        gap_marker=None,
    )


def compute_pool_stats(
    pool_id: str,
    records: list[GachaRecord],
    history_gaps: list[str] | None = None,
) -> PoolStats:
    """从倒序记录列表计算单池保底、平均出金、不歪率与 5★ 明细（按时间从新到旧排列）。

    白银之城保底规则：
    - 限时池（限时剧目 2001 / 限时独白 3001 或含 UP 5★ 记录的池）：仅出 UP 5★（level=4）时重置保底，
      中间歪出非 UP 5★（level=3）不会重置 UP 保底计数。
    - 常驻池（固定剧目 1001 等无 UP 机制卡池）：任意 5★ 重置保底。
    """
    pool_name = get_pool_display_name(pool_id, records)
    pity_cap = POOL_PITY_CAP.get(pool_id, 80)
    gap_set = set(history_gaps or [])

    total = len(records)
    four_count = 0
    three_count = 0
    uses_up_pity = pool_id in ("2001", "3001") or any(
        r.is_five_star and r.is_up for r in records
    )

    # 按时间从旧到新遍历以精准计算每次出金与 UP 保底的消耗抽数
    chronological = list(reversed(records))
    five_pity_counter = 0
    up_pity_counter = 0
    five_stars_chrono: list[FiveStarPull] = []
    crossed_five_gap = False
    crossed_up_gap = False

    for rec in chronological:
        if rec.date in gap_set:
            crossed_five_gap = True
            crossed_up_gap = True
        five_pity_counter += 1
        up_pity_counter += 1
        if rec.is_five_star:
            is_up_reset = rec.is_up if uses_up_pity else True
            five_stars_chrono.append(
                FiveStarPull(
                    item_name=rec.item_name,
                    item_type_name=rec.item_type_name,
                    date=rec.date,
                    level=rec.level,
                    is_up=rec.is_up,
                    pity_used=five_pity_counter,
                    up_pity_used=up_pity_counter,
                    after_gap=crossed_up_gap if (uses_up_pity and rec.is_up) else crossed_five_gap,
                )
            )
            five_pity_counter = 0
            crossed_five_gap = False
            if is_up_reset:
                up_pity_counter = 0
                crossed_up_gap = False
        elif rec.is_four_star:
            four_count += 1
        else:
            three_count += 1

    five_count = len(five_stars_chrono)
    up_count = sum(1 for f in five_stars_chrono if f.is_up)
    off_count = five_count - up_count

    consumed_for_five = sum(f.pity_used for f in five_stars_chrono)
    avg_five = (consumed_for_five / five_count) if five_count > 0 else 0.0

    consumed_for_up = sum(f.up_pity_used for f in five_stars_chrono if f.is_up)
    avg_up = (consumed_for_up / up_count) if up_count > 0 else 0.0

    up_win_rate: float | None = None
    if uses_up_pity and five_count > 0:
        up_win_rate = (up_count / five_count) * 100.0

    current_pity = up_pity_counter if uses_up_pity else five_pity_counter

    # 展示时按最新出金在前排列
    five_stars_desc = list(reversed(five_stars_chrono))

    return PoolStats(
        pool_id=pool_id,
        pool_name=pool_name,
        total=total,
        current_pity=current_pity,
        pulls_since_last_five=five_pity_counter,
        pity_cap=pity_cap,
        uses_up_pity=uses_up_pity,
        five_star_count=five_count,
        four_star_count=four_count,
        three_star_count=three_count,
        up_five_star_count=up_count,
        off_five_star_count=off_count,
        avg_five_star=avg_five,
        avg_up_five_star=avg_up,
        up_win_rate=up_win_rate,
        five_stars=five_stars_desc,
        has_history_gap=bool(gap_set),
    )


def sort_pool_ids(pool_ids: list[str]) -> list[str]:
    order_index = {pid: idx for idx, pid in enumerate(POOL_ORDER)}
    return sorted(pool_ids, key=lambda pid: (order_index.get(pid, 999), pid))
