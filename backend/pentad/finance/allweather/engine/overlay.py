"""兼容导出：原始波动率因子见 factors/volatility.py，暴露路径策略见 sizing.py。"""

from __future__ import annotations

from pentad.finance.allweather.engine.factors.volatility import (
    OVERLAY_VOL_WINDOW,
    TRADING_DAYS_PER_YEAR,
    compute_vol20_series,
    vol20_asof,
)
from pentad.finance.allweather.engine.sizing import (
    OVERLAY_DEFAULT_EXPOSURE,
    OVERLAY_FLOOR,
    OVERLAY_MAX_DECREASE,
    OVERLAY_MAX_INCREASE,
    OVERLAY_VOL_HIGH,
    OVERLAY_VOL_LOW,
    build_exposure_series,
    step_exposure,
    target_exposure,
)

__all__ = [
    "OVERLAY_DEFAULT_EXPOSURE",
    "OVERLAY_FLOOR",
    "OVERLAY_MAX_DECREASE",
    "OVERLAY_MAX_INCREASE",
    "OVERLAY_VOL_HIGH",
    "OVERLAY_VOL_LOW",
    "OVERLAY_VOL_WINDOW",
    "TRADING_DAYS_PER_YEAR",
    "build_exposure_series",
    "compute_vol20_series",
    "step_exposure",
    "target_exposure",
    "vol20_asof",
]
