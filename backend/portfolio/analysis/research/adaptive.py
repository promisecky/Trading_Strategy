"""组合层的信号选择、市场状态及退出对照，仅用于离线逐日重放。

2024 年 8 月沪深两市部分 ETF 同步下跌，9 月又急速反转。硬性等待周线可能追高，
因此分别检验弱市缩仓、峰值保护和闲置时的突破信号。退出不能凭空制造下一次买点。
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import fmean

from portfolio.analysis.research.trend import HALF, volatility_entries

AVERAGE = 60  # 约一个季度
SLOPE_DAYS = 20  # 与一月前均线比较
GIVEBACK = 0.10  # 沿用沪深 300 趋势回撤的数量级，固定跨标的
DAILY_RULE = "daily"
WEEKLY_RULE = "weekly"
WEAK = "weak"
TRAIL = "trail"
BOTH = "both"
FLEX = "flex"
RULES = (DAILY_RULE, WEEKLY_RULE, WEAK, TRAIL, BOTH, FLEX)


@dataclass(frozen=True)
class Regime:
    below: bool
    weak: bool
    strong: bool


def market_states(market: list[dict]) -> dict[str, Regime]:
    """只用当日及以前的沪深 300 收盘，未预热时不启用市场过滤。"""
    closes: list[float] = []
    averages: list[float] = []
    result = {}
    for m in market:
        closes.append(m["close"])
        if len(closes) < AVERAGE:
            result[m["date"]] = Regime(False, False, False)
            continue
        current = fmean(closes[-AVERAGE:])
        averages.append(current)
        prior = averages[-1 - SLOPE_DAYS] if len(averages) > SLOPE_DAYS else current
        below = closes[-1] < current
        result[m["date"]] = Regime(below, below and current < prior, closes[-1] > current > prior)
    return result


def _merge(bars: list[dict], primary: list[dict], extra: list[dict], states: dict[str, Regime]) -> list[dict]:
    """专属买点可以接管突破仓。原策略卖出当天不发第二笔订单。"""
    main = {t["date"]: t for t in primary}
    secondary = {t["date"]: t for t in extra}
    held = overlay = False
    orders = []
    for bar in bars:
        day = bar["date"]
        if day in main:
            event = main[day]
            buying = event["action"] == "BUY"
            if buying != held:
                orders.append(event)
            held, overlay = buying, False
        elif day in secondary:
            event = secondary[day]
            if event["action"] == "BUY" and not held and states[day].strong:
                orders.append({**event, "reason": "强市补充突破，" + event["reason"]})
                held = overlay = True
            elif event["action"] == "SELL" and overlay:
                orders.append(event)
                held = overlay = False
    return orders


def apply_rules(
    bars: list[dict], primary: list[dict], extra: list[dict], states: dict[str, Regime], rule: str, target: float
) -> list[dict]:
    """只在入场定仓，原策略空仓前不重启已经提前退出的同一轮信号。"""
    if rule not in RULES:
        raise ValueError("未知组合规则")
    raw = _merge(bars, primary, extra, states) if rule == FLEX and extra else primary
    sized = volatility_entries(bars, target, raw)
    orders = {t["date"]: t for t in sized}
    history = []
    peak = 0.0
    for b in bars:
        day, price = b["date"], b["close"]
        state = states[day]
        event = orders.get(day)
        if event and event["action"] == "BUY":
            if rule in (WEAK, BOTH, FLEX) and state.weak:
                event["weight"] *= HALF
                event["reason"] += "，弱市减半"
            history.append(event)
            peak = price
        elif peak:
            peak = max(peak, price)
            if event:
                history.append(event)
                peak = 0.0
            elif rule in (TRAIL, BOTH, FLEX) and state.below and price <= peak * (1 - GIVEBACK):
                history.append({"date": day, "price": price, "action": "SELL", "reason": "指数破季线且持仓回落"})
                peak = 0.0
    return history
