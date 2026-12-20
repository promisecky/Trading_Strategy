"""逐只预热，上市前只留空。2020 年十月的中证1000持仓跨过科创上市日，账户不重启。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from focus import TRIO
from selection import Candidates
from universe import checked_assets

from base.analysis.strategy.router import _inject_percentile
from base.analysis.strategy.zz import run_zz_strategy
from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.continuous.launch import Model, idle_dates, ready, supplement
from portfolio.analysis.focus.profiles import NATIVE, Asset
from portfolio.analysis.focus.refine import HIGH, LOW, SMALL, TECH, adjust
from portfolio.analysis.focus.structure import DYNAMIC

TERMS = Setup(capital_fraction=Decimal("0.9"))  # 三槽最多各 30%，动态预算沿用上一版


@dataclass
class History:
    assets: Assets
    dates: list[str]
    starts: dict[str, str | None]
    raw_tech: dict[str, str]  # 共振按过滤前的科创原始事件判断

    def overlay(self, c: str, m: Model, *, idle_only: bool = False) -> Assets:
        result = self.assets.copy()
        stop = self.starts[c] if c == TECH else None
        idle = idle_dates([self.assets[k].events[v] for k, v in TRIO.items()], self.dates) if idle_only else None
        result[c] = supplement(self.assets[c], TRIO[c], m, stop, idle=idle)
        return result


def independent(data: dict, *, margin_through: str | None = None) -> History:
    source = Candidates(data)
    assets = checked_assets(data, source)
    for c, rule in TRIO.items():
        assets.setdefault(c, Asset(c, {}, {}, {rule: {}}))
    starts: dict[str, str | None] = {c: min(a.features, default=None) for c, a in assets.items()}
    starts[TECH] = ready(source.rows[TECH])
    dates = [d for d in source.dates if d >= min(x for x in starts.values() if x)]
    small = assets[SMALL]
    start = starts[SMALL]
    if start:
        mp = (
            source.mp if margin_through is None else {d: value for d, value in source.mp.items() if d <= margin_through}
        )
        rows = _inject_percentile(source.rows[SMALL], source.tp, mp)
        trades = run_zz_strategy(rows, trade_start=start)["trades"]
        events = {t["date"]: t["action"] for t in trades}
        assets[SMALL] = replace(small, events={**small.events, NATIVE: events})
    tech = assets[TECH]
    mature = starts[TECH]
    if any(not mature or d < mature for d in tech.events[NATIVE]):
        raise ArithmeticError("科创长期信号早于预热完成日")
    dynamic = adjust(assets, dates, DYNAMIC)
    # 科创短期信号仅有价格信息，最多使用普通预算，排除小盘共振的额外权重。
    features = dynamic[TECH].features.copy()
    for d, f in tech.features.items():
        if not mature or d < mature:
            features[d] = replace(f, weight=f.weight * LOW / HIGH)
    dynamic[TECH] = replace(dynamic[TECH], features=features)
    return History(dynamic, dates, starts, tech.events.get(NATIVE, {}).copy())
