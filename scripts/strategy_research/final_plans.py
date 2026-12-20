"""固定候选和截断筛选。只有 2024 年末物理截断的数据能进入排名。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import product

from domestic_checks import cut_source
from domestic_diagnostics import _first_fills
from focus import TRIO
from launch_inputs import TERMS, History, independent
from resilience_timing import PRESSURE, STAGED, delay_map
from selection import LOSS_PENALTY, truncate
from universe import overview

from portfolio.analysis.focus.book import GAP, ONE, Setup
from portfolio.analysis.focus.continuous.arrival import postpone
from portfolio.analysis.focus.continuous.execution import Assets, Pool, simulate
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.history import prepare_funds
from portfolio.analysis.focus.domestic.mandate import DEFENSE, GOLD_RULES, STEPS, Policy, assemble, scale
from portfolio.analysis.focus.domestic.policy import TREND
from portfolio.analysis.focus.refine import TECH

CUTOFF = "2024-12-31"
NORMAL_DD = 8  # 上轮平衡版约 6%，允许额外约两个百分点
PRESSURE_DD = 10
TIE = 0.10  # 年化与回撤组合评分的微小差异不值得增加交易
PRIOR = Policy()
MENU = {p.name: p for p in (Policy(s, g, b) for s, g, b in product(STEPS, GOLD_RULES, DEFENSE))}


@dataclass(frozen=True)
class Sample:
    h: History
    adds: Assets
    dates: list[str]


def sample(data: dict, source: dict, end_date: str = "") -> Sample:
    if end_date:
        data, source = truncate(data, end_date), cut_source(source, end_date)
    h = independent(data)
    return Sample(h, prepare_funds(source, h.dates), h.dates)


def prepare(s: Sample, plan: Policy, offset: int = 0, delay: int = 0, window: int = TREND) -> tuple[Assets, Pool]:
    h = s.h
    core = scale(h.assets, h.dates, h.starts[TECH], h.raw_tech, plan.single)
    if delay:
        core = postpone(core, h.dates, delay_map(h.dates, delay))[0]
    return assemble(core, TRIO, s.adds, s.dates, plan, offset, window)


def play(a: Assets, p: Pool, ds: list[str], setup: Setup = TERMS, gap: Decimal = GAP) -> dict:
    terms = replace(setup, slots=len(p), capital_fraction=ONE)
    book = simulate(a, ds, p, terms, STAGED, economical=True, gap=gap)
    verify(book, a, p, terms, STAGED, economical=True, gap=gap)
    return book


def rank(base: dict, stress: dict, changed: bool) -> dict:
    eligible = not changed and base["mdd"] >= -NORMAL_DD and stress["mdd"] >= -PRESSURE_DD
    score = min(base["cagr"], stress["cagr"]) + LOSS_PENALTY * min(base["mdd"], stress["mdd"])
    return {
        "eligible": eligible,
        "score": round(score, 5),
        "base": base,
        "stress": stress,
        "changed": changed,
        "orders": base["buys"] + base["exits"],
    }


def choose(board: dict) -> str:
    good = [k for k, v in board.items() if v["eligible"]]
    if not good:
        return PRIOR.name
    top = max(board[k]["score"] for k in good)
    close = [k for k in good if round(top - board[k]["score"], 5) <= TIE]
    return min(close, key=lambda k: (board[k]["orders"], -board[k]["score"], k))


def select(s: Sample) -> dict:
    if (
        s.dates != s.h.dates
        or s.dates[-1] != CUTOFF
        or any(max(a.bars) > CUTOFF for a in [*s.adds.values(), *s.h.assets.values()])
    ):
        raise ValueError("排名必须使用截断输入")
    reference = _first_fills(play(*prepare(s, PRIOR), s.dates))
    board = {}
    for key, plan in MENU.items():
        a, p = prepare(s, plan)
        b = play(a, p, s.dates)
        stress = play(a, p, s.dates, PRESSURE)
        board[key] = rank(overview(b), overview(stress), _first_fills(b) != reference)
    return {"winner": choose(board), "ranking": board, "cutoff": CUTOFF}
