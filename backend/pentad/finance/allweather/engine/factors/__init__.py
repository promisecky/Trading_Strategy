"""原始因子计算：只做数学/统计计算，不包含策略阈值与仓位参数。"""

from __future__ import annotations

from pentad.finance.allweather.engine.factors.theme import (
    THEME_LOOKBACK_DAYS,
    THEME_MIN_CONSTITUENTS,
    THEME_MULTIPLIER_FLOOR,
    THEME_OUTPUT_SMOOTH_DAYS,
    THEME_RANK_CUTOFF,
    THEME_RANK_MIN_OBS,
    THEME_RANK_WINDOW,
    causal_percentile_ranks,
    map_theme_rank_to_multiplier,
    smooth_theme_multipliers,
)
from pentad.finance.allweather.engine.factors.volatility import (
    OVERLAY_VOL_WINDOW,
    TRADING_DAYS_PER_YEAR,
    compute_vol20_series,
    vol20_asof,
)

__all__ = [
    "OVERLAY_VOL_WINDOW",
    "THEME_LOOKBACK_DAYS",
    "THEME_MIN_CONSTITUENTS",
    "THEME_MULTIPLIER_FLOOR",
    "THEME_OUTPUT_SMOOTH_DAYS",
    "THEME_RANK_CUTOFF",
    "THEME_RANK_MIN_OBS",
    "THEME_RANK_WINDOW",
    "TRADING_DAYS_PER_YEAR",
    "causal_percentile_ranks",
    "compute_vol20_series",
    "map_theme_rank_to_multiplier",
    "smooth_theme_multipliers",
    "vol20_asof",
]
