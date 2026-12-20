"""原信号最多占新单预算的 80%，额外资产使用剩余的入场额度。

2020 年权益组合长时间空仓，独立基金可跨过这段空档。黄金也会长时间下行，
故设置持有与趋势对照。513500 在 2024-12-17 曾提示停复牌风险，禁止用
境外指数或尚未披露的净值代替场内成交。滞后净值偏离不等同实时溢价。
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from math import isfinite
from statistics import fmean, stdev

from portfolio.analysis.focus.continuous.execution import Assets, Pool
from portfolio.analysis.focus.domestic.history import FUNDS, GOLD, HALT, RATIO, RESUME, RULE, US
from portfolio.analysis.focus.profiles import MONTH, Asset
from portfolio.analysis.focus.refine import BUY, HIGH, SELL, WEEK
from portfolio.analysis.research.prices import continuous

HOLD = 0
TREND = 200  # 常用长期方向参照，另测半年与一年
HALF = 120
YEAR = 250
NAV_LAG = 3  # 最少滞后三个本地交易日，超过两周不入场
STALE = 2 * WEEK
PREMIUM = 0.02  # 含滞后、汇率与市场变动的偏离上限
EXTRA = 20  # 三只最高入场预算合计 80% 后的余量
SMALL_SIZE = EXTRA // 2


@dataclass(frozen=True)
class Allocation:
    code: str
    percent: int
    window: int = HOLD
    premium: float | None = PREMIUM
    lag: int = NAV_LAG
    offset: int = 0  # 复核时平移定期观察日，原三只日期固定

    band: float = 0.0  # 仅作黄金均线附近的波动缓冲实验

    def __post_init__(self) -> None:
        if self.code not in FUNDS or not isfinite(self.band) or self.band < 0:
            raise ValueError("基金或缓冲带无效")
        if self.band and (self.code != GOLD or self.window <= MONTH):
            raise ValueError("波动缓冲只用于黄金长期趋势")
        if self.premium is not None and (not isfinite(self.premium) or self.premium < 0):
            raise ValueError("净值偏离阈值非法")
        if not 0 < self.percent <= EXTRA or self.window < 0 or self.lag < NAV_LAG or not 0 <= self.offset < MONTH:
            raise ValueError("额度、均线或净值时延错误")


def deviation(fund: dict, dates: list[str], i: int, close: float, lag: int) -> dict:
    """只检索经济日期不晚于截止日的净值。拆分转换也要等到复牌后生效。"""
    d = dates[i]
    cutoff = dates[i - lag] if i >= lag else ""
    nav = fund["nav"]
    known = sorted(nav)
    j = bisect_right(known, cutoff) - 1
    start = dates[max(0, i - WEEK)]
    warning = any(start <= s < d for s, _, _ in fund["warnings"])
    if j < 0 or known[j] < dates[max(0, i - STALE)]:
        return {"date": d, "nav_date": None, "gap": None, "warning": warning}
    src = known[j]
    unit = nav[src] / RATIO if src < HALT and d >= RESUME else nav[src]
    return {"date": d, "nav_date": src, "gap": close / unit - 1, "warning": warning}


def _signal(a: Asset, f: dict, start_date: str, plan: Allocation) -> tuple[dict, list[dict]]:
    series = continuous(list(a.bars.values()))
    px = [b["close"] for b in series]
    days = list(a.bars)
    first = bisect_left(days, start_date) + plan.offset
    result = {}
    evidence = []
    for i in range(first, len(days), MONTH):
        d = days[i]
        if i + 1 < plan.window or d not in a.features:
            continue
        if plan.window:
            ma = fmean(px[i + 1 - plan.window : i + 1])
            width = 0.0
            if plan.band:
                width = ma * plan.band * stdev(px[j] / px[j - 1] - 1 for j in range(i + 1 - MONTH, i + 1))
            if px[i] <= ma - width:
                result[d] = SELL
                continue
            if px[i] <= ma + width:
                continue
        if a.code == US:
            raw = deviation(f, days, i, a.bars[d]["close"], plan.lag)
            allowed = plan.premium is None or (
                raw["gap"] is not None and raw["gap"] <= plan.premium and not raw["warning"]
            )
            evidence.append({**raw, "allowed": allowed})
            if not allowed:
                continue
        result[d] = BUY
    return result, evidence


def compose(
    core: Assets, pool: Pool, addons: Assets, data: dict, start_date: str, plans: tuple[Allocation, ...]
) -> tuple[Assets, Pool, dict]:
    """引擎按槽均分，乘槽数还原绝对预算。只在新入场时分配，持有中不主动再平衡。"""
    codes = {p.code for p in plans}
    if len(codes) != len(plans) or codes & pool.keys() or sum(p.percent for p in plans) > EXTRA:
        raise ValueError("基金重复或预留不足")
    slots = len(pool) + len(plans)
    merged = {}
    evidence = {}
    for c in pool:
        a = core[c]
        # 原策略每槽上限 30%，其中红利已降到 20%。
        fs = {d: replace(f, weight=f.weight * HIGH * slots) for d, f in a.features.items()}
        merged[c] = replace(a, features=fs)
    for p in plans:
        a = addons[p.code]
        events, evidence[p.code] = _signal(a, data["funds"][p.code], start_date, p)
        fs = {d: replace(f, weight=p.percent * slots / 100) for d, f in a.features.items()}
        merged[p.code] = replace(a, events={RULE: events}, features=fs)
    return merged, {**pool, **{p.code: RULE for p in plans}}, evidence
