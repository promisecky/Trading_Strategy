"""双周期顺势实验。周线判断方向，日线选择入场和退出，价格均为全收益等价价。

2024-09-25 的急反转与 2026-10-28 的假反弹说明，长周期过滤可能挡住真反转，
也可能减少逆势接刀。只使用上周及更早的周收盘，不回填尚未完成的周线。
这是一组可检验的自定规则，不假设主观图形或任何专有课程指标。
"""

from __future__ import annotations

from datetime import date
from math import sqrt
from statistics import fmean, stdev

WEEKS = 30  # 大约七个月，过滤长期下行
SLOPE = 4  # 与约一个月前比较，检验趋势方向
BREAKOUT = 20  # 前一个交易月，排除信号当天
EXIT = 10  # 半个交易月，退出比入场更快
RECLAIM = "reclaim"
CHANNEL = "channel"
DAILY_ONLY = "daily_only"
FIXED_HALF = "fixed_half"
SOFT = "soft"
ENTRY_GATE = "entry_gate"
EXIT_GATE = "exit_gate"
HALF = 0.5  # 半仓对照，区分缩仓的影响与周线状态本身
LOOKBACK = 60  # 沿用分型策略的近三个月窗口
SESSIONS = 243


def _weekly_flags(bars: list[dict], weeks: int) -> list[bool]:
    """本周的首根日线到来时才能封存上一周，适应节假日和交易周跨年。"""
    closes: list[float] = []
    flags = []
    previous = None
    rising = False
    for i, bar in enumerate(bars):
        week = date.fromisoformat(bar["date"]).isocalendar()[:2]
        if previous is not None and week != previous:
            closes.append(bars[i - 1]["close"])
            if len(closes) >= weeks + SLOPE:
                recent = fmean(closes[-weeks:])
                prior = fmean(closes[-weeks - SLOPE : -SLOPE])
                rising = closes[-1] > recent > prior
        previous = week
        flags.append(rising)
    return flags


def trend_signals(
    bars: list[dict], mode: str = CHANNEL, weeks: int = WEEKS, days: int = BREAKOUT, start_date: str = ""
) -> list[dict]:
    """基准用突破，另测收复均线以及取消周线过滤的对照。次开盘执行由外层负责。"""
    if mode not in (RECLAIM, CHANNEL, DAILY_ONLY, FIXED_HALF, SOFT, ENTRY_GATE, EXIT_GATE) or weeks <= 0 or days <= 0:
        raise ValueError("检查时间窗口和进场模式")
    flags = _weekly_flags(bars, weeks)
    closes = [b["close"] for b in bars]
    result = []
    holding = False
    for i in range(max(days, EXIT), len(bars)):
        day = bars[i]["date"]
        if day < start_date:
            continue
        px = closes[i]
        long_ok = flags[i] or mode in (DAILY_ONLY, FIXED_HALF, SOFT, EXIT_GATE)
        if holding:
            # 单独考察周趋势从强转弱的首日离场，不能让弱势中刚买入的仓位次日无条件卖出。
            loss = flags[i - 1] and not flags[i] and mode in (CHANNEL, RECLAIM, EXIT_GATE)
            if not loss and px >= min(b["low"] for b in bars[i - EXIT : i]):
                continue
            why = "周线趋势失效" if loss else f"跌破前{EXIT}日低点"
        elif long_ok:
            if mode == RECLAIM:
                if closes[i - 1] > fmean(closes[i - days : i]) or px <= fmean(closes[i - days + 1 : i + 1]):
                    continue
                why = f"周趋势向上，收复{days}日均线"
            else:
                if px <= max(b["high"] for b in bars[i - days : i]):
                    continue
                why = ("周趋势向上，" if flags[i] else "") + f"突破前{days}日高点"
        else:
            continue
        weight = HALF if mode == FIXED_HALF or (mode == SOFT and not flags[i]) else 1.0
        result.append(
            {
                "date": day,
                "price": px,
                "action": "SELL" if holding else "BUY",
                "reason": why,
                "weight": 1.0 if holding else weight,
            }
        )
        holding = not holding
    return result


def volatility_entries(bars: list[dict], target: float, signals: list[dict] | None = None) -> list[dict]:
    """延迟确认可能变成追高。保留日线突破时机，只用信号日及以前收益决定买入仓位。"""
    if not 0 < target <= 1:
        raise ValueError("目标波动率应为正的小数")
    indexes = {b["date"]: i for i, b in enumerate(bars)}
    returns = [b["close"] / a["close"] - 1 for a, b in zip(bars, bars[1:])]
    orders: list[dict] = []
    base = trend_signals(bars, mode=DAILY_ONLY) if signals is None else signals
    for original in base:
        signal = original.copy()
        i = indexes[signal["date"]]
        if signal["action"] == "BUY":
            if i < LOOKBACK:
                continue
            sigma = stdev(returns[i - LOOKBACK : i]) * sqrt(SESSIONS)
            signal["weight"] = min(1.0, target / sigma) if sigma else 1.0
        elif not orders or orders[-1]["action"] != "BUY":
            continue
        orders.append(signal)
    return orders
