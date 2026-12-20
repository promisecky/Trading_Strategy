"""上市初期只有价格可用。2021 年科创50先下跌，五月才出现季度新高。

趋势补充只操作主策略空档。长期预热完成当日收盘才允许交接；
短期买点不参与其他资产的确认或加仓。所有比较使用衔接权益事件的价格。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from statistics import fmean

from portfolio.analysis.focus.profiles import MONTH, QUARTER, Asset
from portfolio.analysis.focus.refine import BUY, SELL, Events
from portfolio.analysis.research.prices import continuous

MATURE_BARS = 250 + MONTH  # 科创50 MA250 及 20 日前的 MA250
BREAK = "break"
TREND = "trend"
WINDOWS = (QUARTER, 90, 2 * QUARTER)  # 一季度至半年
EXITS = (10, MONTH, 30)  # 半月至一个半月，测试退出敏感性


@dataclass(frozen=True)
class Model:
    mode: str
    days: int
    stop: int = MONTH

    def __post_init__(self) -> None:
        if self.mode not in (BREAK, TREND) or self.days not in WINDOWS or self.stop not in EXITS:
            raise ValueError("未知的上市初期规则")

    @property
    def name(self) -> str:
        return f"{self.mode}_{self.days}_{self.stop}"


def ready(rows: list[dict]) -> str | None:
    """不要求当日已经满足买点，仅要求均线和滞后的份额变化可以计算。"""
    return next((r["date"] for r in rows[MATURE_BARS - 1 :] if r.get("shares_delta_yi") is not None), None)


def _entry(bars: list[dict], i: int, m: Model) -> bool:
    close = bars[i]["close"]
    if m.mode == BREAK:
        return close > max(b["high"] for b in bars[i - m.days : i])
    ma = fmean(b["close"] for b in bars[i - m.days + 1 : i + 1])
    return close > ma and fmean(b["close"] for b in bars[i - MONTH + 1 : i + 1]) > ma


def idle_dates(signals: list[Events], dates: list[str]) -> set[str]:
    """只看当日收盘后是否有主策略要求持有，未能成交的主信号也占用其有效期。"""
    if dates != sorted(set(dates)):
        raise ValueError("日历错序")
    live: set[int] = set()
    allowed = set()
    for d in dates:
        for i, events in enumerate(signals):
            if events.get(d) == BUY:
                live.add(i)
            elif events.get(d) == SELL:
                live.discard(i)
        if not live:
            allowed.add(d)
    return allowed


def supplement(a: Asset, rule: str, model: Model, until: str | None = None, *, idle: set[str] | None = None) -> Asset:
    """日期上限为空时不预判未来成熟日。主策略信号优先，交接时若有主买点则继续持有。"""
    bars = continuous(list(a.bars.values()))
    events: Events = {}
    primary = extra = False
    for i, b in enumerate(bars):
        d = b["date"]
        action = a.events[rule].get(d)
        if action:
            primary = action == BUY
            extra = False
            events[d] = action
        elif (until is not None and d >= until) or (idle is not None and d not in idle):
            if extra:
                events[d] = SELL
                extra = False
        elif not primary and d in a.features and i >= model.days:
            if extra:
                if b["close"] < min(bar["low"] for bar in bars[i - model.stop : i]):
                    events[d] = SELL
                    extra = False
            elif _entry(bars, i, model):
                events[d] = BUY
                extra = True
    return replace(a, events={**a.events, rule: events})
