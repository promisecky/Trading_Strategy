"""离线三只组合。底部信号共现可能反映市场风险释放，也可能集中同一种风险。

2023 年科创三笔孤立买点均亏损，2024-06-26 同日买点也曾失败。只看过去的新增信号。
2017-11 中证1000长期阴跌，2024 年 8 月却在大涨前破位。失效退出后只在原信号
仍有效时允许重新确认。对照组保留所有交易，单独检验放大共同信号仓位的效果。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from portfolio.analysis.focus.profiles import HALF_MONTH, NATIVE, Asset
from portfolio.analysis.research.prices import continuous

SMALL = "512100"
TECH = "588000"
INCOME = "515080"
WEEK = 5  # 同一交易周的长度，滚动计算，含信号当天
MUTUAL = "mutual"
DIVERSIFY = "diversify"
FIXED = "fixed"
LOW = 0.2
HIGH = 0.3  # 以原 20% 为基准，加半档，保留至少 10% 初始预算余量
BUY = "BUY"
SELL = "SELL"
Events = dict[str, str]


@dataclass(frozen=True)
class Design:
    breadth: int = 0  # 0 保留全部科创信号，正值为中证1000买点的有效天数
    stale: int = 0  # 0 不干预原卖出
    resume: bool = True
    budget: str = FIXED

    def __post_init__(self) -> None:
        if min(self.breadth, self.stale) < 0 or self.budget not in (FIXED, MUTUAL, DIVERSIFY):
            raise ValueError("无效的观察期或分配方案")


def recent_buys(events: Events, dates: list[str], days: int) -> set[str]:
    """使用共同交易日历计时。最后一次原始买点即使未成交也可提供市场信息。"""
    if days <= 0 or dates != sorted(set(dates)):
        raise ValueError("无效观察期或日历")
    last = -days
    active = set()
    for i, d in enumerate(dates):
        if events.get(d) == BUY:
            last = i
        if i - last < days:
            active.add(d)
    return active


def confirm(events: Events, allowed: set[str]) -> Events:
    """在原始入场日作判断。后来的信号不能补买，取消未入场轮次的对应卖单。"""
    accepted = {}
    live = False
    for d, action in sorted(events.items()):
        if action == BUY:
            live = d in allowed
        if live:
            accepted[d] = action
        if action == SELL:
            live = False
    return accepted


def guard(asset: Asset, days: int, resume: bool) -> Events:
    """相对原信号连续收盘价判断失败，避免将尚未获知的成交价格用于决策。"""
    native = asset.events[NATIVE]
    if not days:
        return native.copy()
    if days < 0:
        raise ValueError("观察期必须非负")
    series = continuous(list(asset.bars.values()))
    closes = [b["close"] for b in series]
    origin = None
    live = False
    events = {}
    for i, b in enumerate(series):
        d = b["date"]
        if native.get(d) == SELL:
            if live:
                events[d] = SELL
            origin = None
            live = False
        elif native.get(d) == BUY:
            origin = i
            live = True
            events[d] = BUY
        elif origin is not None and i >= HALF_MONTH:
            recent = closes[i - HALF_MONTH : i]
            if live and i - origin >= days and closes[i] < min(closes[origin], min(recent)):
                events[d] = SELL
                live = False
            elif resume and not live and closes[i] > max(recent):
                events[d] = BUY
                live = True
    return events


def _scale(asset: Asset, other: set[str], budget: str) -> Asset:
    """组合按每槽 30% 运行，信息不足时保持 20%。仅影响新买单，绝不追溯调整。"""
    features = {}
    for d, f in asset.features.items():
        paired = d in other
        enlarged = asset.code != INCOME and (paired if budget == MUTUAL else not paired)
        features[d] = f if enlarged else replace(f, weight=f.weight * LOW / HIGH)
    return replace(asset, features=features)


def adjust(assets: dict[str, Asset], dates: list[str], spec: Design) -> dict[str, Asset]:
    """在副本上修改，避免污染其他候选。两侧均看未过滤前的原始信号，避免循环引用。"""
    result = assets.copy()
    sm, tech = assets[SMALL], assets[TECH]
    if spec.stale:
        result[SMALL] = replace(sm, events={**sm.events, NATIVE: guard(sm, spec.stale, spec.resume)})
    if spec.breadth:
        allowed = recent_buys(sm.events[NATIVE], dates, spec.breadth)
        accepted = confirm(tech.events[NATIVE], allowed)
        result[TECH] = replace(tech, events={**tech.events, NATIVE: accepted})
    if spec.budget != FIXED:
        for c, a in result.items():
            other = tech if c == SMALL else sm
            result[c] = _scale(a, recent_buys(other.events[NATIVE], dates, WEEK), spec.budget)
    return result
