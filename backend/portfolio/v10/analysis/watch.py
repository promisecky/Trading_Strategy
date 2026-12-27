"""展示当日收盘可验证的观察值。2026-07-30 科创信号获确认，次日仍因高开未成交。
观测不生成委托。均线和轨道按连续价计算，除以当日衔接系数后供用户与实价对照。
"""

from __future__ import annotations

from statistics import fmean, stdev

from portfolio.analysis.focus.domestic.history import BOND, GOLD
from portfolio.analysis.focus.domestic.policy import TREND
from portfolio.analysis.focus.profiles import HALF_MONTH, MONTH, QUARTER, RECOVERY
from portfolio.analysis.focus.refine import BUY, SMALL, TECH, WEEK
from portfolio.analysis.research.prices import continuous
from portfolio.v10.analysis.leader import Leader
from portfolio.v10.analysis.model import Replay
from portfolio.v10.analysis.r32 import Candidate


def observation(r: Replay, code: str, day: str | None = None) -> str:
    d = day or r.book["dates"][-1]
    days = r.calendar[: r.calendar.index(d) + 1]
    a = r.assets[code]
    if code.endswith("+"):
        return "仅主仓已成交且浮盈时可追加，每轮一次，与主仓共享成交容量"
    if code == BOND and isinstance(r, Candidate):
        return "国债首次预算上限 30%，宽基主仓获准即释放"
    if code == BOND:
        return "首次建仓上限 30%，持有中不补仓"
    if code == SMALL:
        if d < r.tech_start:
            return (
                "科创尚未完成预热，独立入场上限 50%" if isinstance(r, Leader) else "科创尚未完成预热，独立入场上限 20%"
            )
        paired = any(r.raw_tech.get(t) == BUY for t in days[-WEEK:])
        if isinstance(r, Candidate):
            return "近 5 日科创独立观察" + ("已触发" if paired else "未触发")
        return "近 5 日科创原始买点" + ("已出现" if paired else "未出现")
    if code == TECH:
        small = (r.raw_small or {}) if isinstance(r, Leader) else r.assets[SMALL].events[r.pool[SMALL]]
        paired = any(small.get(t) == BUY for t in days[-HALF_MONTH:])
        prior, latest = (a.bars[t].get("shares") for t in days[-3:-1])
        flow = "缺失" if prior is None or latest is None else f"{latest - prior:+.4f} 亿份"
        if isinstance(r, Candidate) and not paired:
            return f"近 10 日无小盘原始买点，另查同日接近门槛的证据，{days[-2][5:]} 份额变化 {flow}"
        return ("近 10 日小盘已确认" if paired else "近 10 日小盘未确认") + f"，{days[-2][5:]} 份额变化 {flow}"
    series = continuous([bar for date, bar in a.bars.items() if date <= d])
    prices = [bar["close"] for bar in series]
    ratio = a.bars[d]["close"] / prices[-1]
    if code == GOLD:
        mean = fmean(prices[-TREND:]) * ratio
        width = mean * stdev(prices[j] / prices[j - 1] - 1 for j in range(-MONTH, 0))
        return f"下轨 {mean - width:.3f} · 上轨 {mean + width:.3f}"
    peak = max(prices[-1 - QUARTER : -1])
    drawdown = min(prices[-1 - HALF_MONTH : -1]) / peak - 1
    high = max(prices[-1 - RECOVERY : -1]) * ratio
    ma = fmean(prices[-QUARTER:]) * ratio
    low = min(t["low"] for t in series[-1 - HALF_MONTH : -1]) * ratio
    return f"前期回落 {drawdown:.1%} · 三日高收 {high:.3f} · MA60 {ma:.3f} · 十日低 {low:.3f}"
