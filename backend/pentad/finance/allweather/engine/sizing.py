"""策略层仓位缩放：波动率暴露路径、主题风险乘数与有效进攻暴露。

这一层只承载策略参数与映射，不负责原始因子计算（原始因子见 factors/）；
默认参数保持 allweather-v7/v8 冻结口径（v8 在固定节点额外叠加拆分共识保护）。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from pentad.finance.allweather.engine.factors.theme import (
    THEME_MULTIPLIER_FLOOR,
    THEME_OUTPUT_SMOOTH_DAYS,
    THEME_RANK_CUTOFF,
    THEME_RANK_MIN_OBS,
    THEME_RANK_WINDOW,
    causal_percentile_ranks,
    map_theme_rank_to_multiplier,
    smooth_theme_multipliers,
)
from pentad.finance.allweather.engine.factors.volatility import vol20_asof


@dataclass(frozen=True)
class ExposurePolicy:
    """进攻暴露路径参数（默认值即 v6 冻结参数）。"""

    vol_low: float = 0.20
    vol_high: float = 0.35
    floor: float = 0.20
    max_decrease: float = 0.20
    max_increase: float = 0.10
    default_exposure: float = 1.0


@dataclass(frozen=True)
class ThemeOverlayPolicy:
    """行业/主题份额过热结构乘数参数（默认值即 v6 冻结参数）。"""

    rank_window: int = THEME_RANK_WINDOW
    rank_min_obs: int = THEME_RANK_MIN_OBS
    rank_cutoff: float = THEME_RANK_CUTOFF
    multiplier_floor: float = THEME_MULTIPLIER_FLOOR
    smooth_days: int = THEME_OUTPUT_SMOOTH_DAYS


DEFAULT_EXPOSURE_POLICY = ExposurePolicy()
DEFAULT_THEME_OVERLAY_POLICY = ThemeOverlayPolicy()

OVERLAY_VOL_LOW = DEFAULT_EXPOSURE_POLICY.vol_low
OVERLAY_VOL_HIGH = DEFAULT_EXPOSURE_POLICY.vol_high
OVERLAY_FLOOR = DEFAULT_EXPOSURE_POLICY.floor
OVERLAY_MAX_DECREASE = DEFAULT_EXPOSURE_POLICY.max_decrease
OVERLAY_MAX_INCREASE = DEFAULT_EXPOSURE_POLICY.max_increase
OVERLAY_DEFAULT_EXPOSURE = DEFAULT_EXPOSURE_POLICY.default_exposure


def target_exposure(
    vol20: float | None,
    policy: ExposurePolicy = DEFAULT_EXPOSURE_POLICY,
) -> float:
    """给定信号日收盘后的年化 vol20，返回次日目标进攻暴露。"""
    if vol20 is None or not math.isfinite(vol20):
        return policy.default_exposure
    stress = (float(vol20) - policy.vol_low) / (policy.vol_high - policy.vol_low)
    stress = min(1.0, max(0.0, stress))
    return policy.floor + (1.0 - policy.floor) * (1.0 - stress)


def step_exposure(
    prev_exposure: float,
    vol20: float | None,
    policy: ExposurePolicy = DEFAULT_EXPOSURE_POLICY,
) -> float:
    """从上一日暴露按速度上限向目标暴露移动，结果固定到 8 位小数。"""
    prev = min(1.0, max(0.0, float(prev_exposure)))
    target = target_exposure(vol20, policy)
    if target < prev:
        value = max(target, prev - policy.max_decrease)
    elif target > prev:
        value = min(target, prev + policy.max_increase)
    else:
        value = prev
    return round(min(1.0, max(0.0, value)), 8)


def build_exposure_series(
    dates: Sequence[str],
    vol_dates: Sequence[str],
    vols: Sequence[float],
    policy: ExposurePolicy = DEFAULT_EXPOSURE_POLICY,
) -> dict[str, float]:
    """逐日因果生成暴露序列：T 日暴露使用 T-1 收盘信号；首日默认 1.0。"""
    date_list = list(dates)
    result: dict[str, float] = {}
    prev = policy.default_exposure
    for index, day in enumerate(date_list):
        if index == 0:
            exposure = policy.default_exposure
        else:
            signal_date = date_list[index - 1]
            exposure = step_exposure(prev, vol20_asof(signal_date, vol_dates, vols), policy)
        result[day] = exposure
        prev = exposure
    return result


def clamp_theme_multiplier(value: float) -> float:
    return round(min(1.0, max(0.0, float(value))), 8)


def combine_attack_exposure(overlay_exposure: float, theme_risk_multiplier: float) -> float:
    """固定节点实际进攻暴露 = 波动率路径暴露 × 主题结构乘数。"""
    return round(min(1.0, max(0.0, float(overlay_exposure) * float(theme_risk_multiplier))), 8)


def theme_risk_multipliers_with_policy(
    growth: Sequence[float | None],
    policy: ThemeOverlayPolicy = DEFAULT_THEME_OVERLAY_POLICY,
) -> list[float]:
    ranks = causal_percentile_ranks(
        growth, window=policy.rank_window, min_obs=policy.rank_min_obs
    )
    raw = [
        map_theme_rank_to_multiplier(
            rank, cutoff=policy.rank_cutoff, floor=policy.multiplier_floor
        )
        for rank in ranks
    ]
    smoothed = smooth_theme_multipliers(raw, policy.smooth_days)
    return [round(max(0.0, min(1.0, float(value))), 8) for value in smoothed]


def theme_risk_multipliers_from_growth(
    growth: Sequence[float | None],
    *,
    rank_window: int = THEME_RANK_WINDOW,
    rank_min_obs: int = THEME_RANK_MIN_OBS,
    smooth_days: int = THEME_OUTPUT_SMOOTH_DAYS,
) -> list[float]:
    """策略层：把宏观事实中的原始份额增长率转换为过热结构乘数（0.5~1.0）。"""
    policy = ThemeOverlayPolicy(
        rank_window=rank_window,
        rank_min_obs=rank_min_obs,
        smooth_days=smooth_days,
    )
    return theme_risk_multipliers_with_policy(growth, policy)
