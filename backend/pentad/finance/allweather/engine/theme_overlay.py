"""兼容导出：主题因子数学见 factors/theme.py，策略映射见 sizing.py。"""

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
from pentad.finance.allweather.engine.sizing import theme_risk_multipliers_from_growth

__all__ = [
    "THEME_LOOKBACK_DAYS",
    "THEME_MIN_CONSTITUENTS",
    "THEME_MULTIPLIER_FLOOR",
    "THEME_OUTPUT_SMOOTH_DAYS",
    "THEME_RANK_CUTOFF",
    "THEME_RANK_MIN_OBS",
    "THEME_RANK_WINDOW",
    "causal_percentile_ranks",
    "map_theme_rank_to_multiplier",
    "smooth_theme_multipliers",
    "theme_risk_multipliers_from_growth",
]
