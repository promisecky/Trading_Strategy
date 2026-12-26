"""原始波动率因子计算：沪深300 20 日已实现年化波动率（纯数学，不含策略阈值）。"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence

OVERLAY_VOL_WINDOW = 20
TRADING_DAYS_PER_YEAR = 252.0


def compute_vol20_series(closes: Mapping[str, float]) -> tuple[list[str], list[float]]:
    """按日期顺序计算年化 20 日已实现波动率（样本标准差 ddof=1）。

    收益按有收盘价的日期序列计算，每个日期只使用该日及之前的收盘价。
    """
    dates = sorted(closes)
    vols: list[float] = []
    out_dates: list[str] = []
    returns: list[float] = []
    for index in range(1, len(dates)):
        prev = closes[dates[index - 1]]
        cur = closes[dates[index]]
        returns.append(cur / prev - 1.0 if prev > 0 and cur > 0 else 0.0)
        if len(returns) >= OVERLAY_VOL_WINDOW:
            window = returns[-OVERLAY_VOL_WINDOW:]
            mean = sum(window) / OVERLAY_VOL_WINDOW
            var = sum((ret - mean) ** 2 for ret in window) / (OVERLAY_VOL_WINDOW - 1)
            vol = math.sqrt(max(var, 0.0)) * math.sqrt(TRADING_DAYS_PER_YEAR)
            out_dates.append(dates[index])
            vols.append(vol)
    return out_dates, vols


def vol20_asof(
    signal_date: str,
    vol_dates: Sequence[str],
    vols: Sequence[float],
) -> float | None:
    """返回不晚于 signal_date 的最近一个 vol20（严格只回看）。"""
    idx = bisect_right(vol_dates, signal_date) - 1
    if idx < 0:
        return None
    return vols[idx]
