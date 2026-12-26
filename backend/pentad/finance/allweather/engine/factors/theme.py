"""主题份额过热因子：因果分位、分位映射与尾随平滑（纯数学，不含策略参数对象）。"""

from __future__ import annotations

from collections.abc import Sequence

THEME_LOOKBACK_DAYS = 20
THEME_RANK_WINDOW = 250
THEME_RANK_MIN_OBS = 250
THEME_MIN_CONSTITUENTS = 10
THEME_RANK_CUTOFF = 0.80
THEME_MULTIPLIER_FLOOR = 0.50
THEME_OUTPUT_SMOOTH_DAYS = 3


def map_theme_rank_to_multiplier(
    rank: float | None,
    *,
    cutoff: float = THEME_RANK_CUTOFF,
    floor: float = THEME_MULTIPLIER_FLOOR,
) -> float:
    """将分位映射为原始 multiplier：前 20% 不罚分，过热区间线性降至 0.50。"""
    if rank is None:
        return 1.0
    if rank <= cutoff:
        return 1.0
    position = (rank - cutoff) / (1.0 - cutoff)
    raw = 1.0 - (1.0 - floor) * position
    return max(floor, min(1.0, raw))


def smooth_theme_multipliers(
    raw_multipliers: Sequence[float],
    window: int = THEME_OUTPUT_SMOOTH_DAYS,
) -> list[float]:
    """因果尾随均值平滑：只用 <= T 的原始 multiplier。"""
    smoothed: list[float] = []
    running_sum = 0.0
    for index, value in enumerate(raw_multipliers):
        running_sum += value
        if index >= window:
            running_sum -= raw_multipliers[index - window]
        smoothed.append(running_sum / float(min(index + 1, window)))
    return smoothed


def causal_percentile_ranks(
    values: Sequence[float | None],
    window: int = THEME_RANK_WINDOW,
    min_obs: int = THEME_RANK_MIN_OBS,
) -> list[float | None]:
    """因果滚动分位：当前值在最近 window 个有效观测中的占比（含当日）。

    个别日期缺失（None）时跳过并向前补足有效观测，避免单日数据缺口让信号
    静默失效 250 个交易日；有效观测仍不足 min_obs 时返回 None。
    """
    ranks: list[float | None] = [None] * len(values)
    for index, value in enumerate(values):
        if value is None:
            continue
        observed: list[float] = []
        position = index
        while position >= 0 and len(observed) < window:
            item = values[position]
            if item is not None:
                observed.append(item)
            position -= 1
        if len(observed) < min_obs:
            continue
        ranks[index] = sum(1 for item in observed if item <= value) / float(len(observed))
    return ranks
