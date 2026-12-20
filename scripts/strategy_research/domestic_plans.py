"""冻结的人民币二级市场基金候选。额外额度来自原账户的空闲预算，资金和费用共享。"""

from __future__ import annotations

from dataclasses import dataclass, replace

from focus import TRIO
from launch_inputs import TERMS
from resilience_timing import STAGED

from portfolio.analysis.focus.book import ONE, Setup
from portfolio.analysis.focus.continuous.execution import Assets, simulate
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.history import BOND, FUNDS, GOLD, MONEY, RULE, US
from portfolio.analysis.focus.domestic.policy import EXTRA, HALF, HOLD, SMALL_SIZE, TREND, YEAR, Allocation, compose
from portfolio.analysis.focus.refine import BUY, INCOME

LABELS = {GOLD: "gold", BOND: "bond", MONEY: "money", US: "us"}
# 仅做跨境入场条件的灵敏度测试。None 不过滤，5% 刻意宽松。
GAPS = {"free": None, "par": 0.0, "wide": 0.05}
WINDOWS = (HOLD, HALF, TREND, YEAR)
SIZES = (SMALL_SIZE, EXTRA)


@dataclass(frozen=True)
class Plan:
    extras: tuple[Allocation, ...] = ()
    omit_red: bool = False
    skip_gold: tuple[tuple[str, str], ...] = ()  # 仅事后集中度压力测试


@dataclass(frozen=True)
class Tape:
    core: Assets
    additions: Assets
    source: dict
    dates: list[str]


def plans() -> dict[str, Plan]:
    pool = {"base": Plan()}
    for c in FUNDS:
        for size in SIZES:
            for window in WINDOWS:
                pool[f"{LABELS[c]}_{size}_{window}"] = Plan((Allocation(c, size, window),))
    for window in (HOLD, TREND):
        first = Allocation(GOLD, SMALL_SIZE, window)
        for other in (BOND, MONEY):
            pool[f"pair_{LABELS[other]}_{window}"] = Plan((first, Allocation(other, SMALL_SIZE)))
        pool[f"replace_{window}"] = Plan((Allocation(GOLD, EXTRA, window),), True)
        for label, gap in GAPS.items():
            pool[f"us_{label}_{window}"] = Plan((Allocation(US, EXTRA, window, gap),))
    return pool


def run(tape: Tape, plan: Plan, terms: Setup = TERMS) -> tuple[dict, Assets, dict]:
    dates = tape.dates
    if plan.extras:
        core = {k: v for k, v in TRIO.items() if not plan.omit_red or k != INCOME}
        a, p, e = compose(tape.core, core, tape.additions, tape.source, dates[0], plan.extras)
        if plan.skip_gold:
            g = a[GOLD]
            filtered = {
                d: v
                for d, v in g.events[RULE].items()
                if v != BUY or not any(start <= d <= end for start, end in plan.skip_gold)
            }
            a[GOLD] = replace(g, events={RULE: filtered})
        terms = replace(terms, slots=len(p), capital_fraction=ONE)
    else:
        a, p, e = tape.core, TRIO, {}
    book = simulate(a, dates, p, terms, STAGED, economical=True)
    verify(book, a, p, terms, STAGED, economical=True)
    return book, a, e
