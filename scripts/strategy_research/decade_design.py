"""固定三只的顺序实验。只用截至 2024 年的快照定规则，保留同预算、不同预算两种答案。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from focus import TRIO, compare, evaluate
from shortlist import BUDGET
from universe import SPECIAL, TRAIN

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.profiles import HALF_MONTH, MONTH, QUARTER, Asset
from portfolio.analysis.focus.refine import DIVERSIFY, FIXED, MUTUAL, WEEK, Design, adjust

# 对应原方案每槽 20%，中间对照 25%，上限 30%。动态方案使用 30% 上限，按信号降档。
MID = "0.75"
UPPER = "0.9"
ENTRY = {
    "all": Design(),
    "same": Design(1),
    "week": Design(WEEK),
    "fortnight": Design(HALF_MONTH),
    "month": Design(MONTH),
}
EXIT = {
    "original": Design(),
    "one": Design(stale=MONTH),
    "two": Design(stale=2 * MONTH),
    "quarter": Design(stale=QUARTER),
    "no_return": Design(stale=MONTH, resume=False),
}
CAPITAL = {
    "flat20": (FIXED, BUDGET),
    "flat25": (FIXED, MID),
    "flat30": (FIXED, UPPER),
    "together": (MUTUAL, UPPER),
    "apart": (DIVERSIFY, UPPER),
}
Trial = tuple[Design, str]


def replay(assets: dict[str, Asset], dates: list[str], trial: Trial, start_date: str, keep: bool = False) -> dict:
    spec, fraction = trial
    if spec.budget != FIXED and fraction != UPPER:
        raise ValueError("动态档位必须与每槽 30% 配套")
    selected = adjust(assets, dates, spec)
    interval = [d for d in dates if d >= start_date]
    return compare(selected, interval, {d[:4]: TRIO for d in interval}, fraction, keep)


def screen(assets: dict[str, Asset], dates: list[str], trials: dict[str, Trial], start_date: str) -> tuple[str, dict]:
    if dates[-1] != TRAIN or any(max(a.bars) > TRAIN for a in assets.values()):
        raise ValueError("筛选必须使用已物理截断的历史")
    return pick({key: replay(assets, dates, t, start_date) for key, t in trials.items()})


def pick(results: dict) -> tuple[str, dict]:
    passed = [key for key, item in results.items() if item["eligible"]]
    if not passed:
        raise ValueError("没有满足组合回撤限制的候选")
    winner = max(passed, key=lambda k: results[k]["score"])
    return winner, results


def choose(assets: dict[str, Asset], dates: list[str]) -> tuple[dict, dict[str, Trial]]:
    """分开比较入场及退出。组合后再定预算，各阶段同分按表中顺序选择。"""
    entry, buys = screen(assets, dates, {k: (s, BUDGET) for k, s in ENTRY.items()}, SPECIAL)
    exit_rule, sells = screen(assets, dates, {k: (s, BUDGET) for k, s in EXIT.items()}, dates[0])
    combined = replace(EXIT[exit_rule], breadth=ENTRY[entry].breadth)
    sizes = {k: (replace(combined, budget=mode), f) for k, (mode, f) in CAPITAL.items()}
    allocation, weights = screen(assets, dates, sizes, SPECIAL)
    decisions = {"entry": entry, "exit": exit_rule, "allocation": allocation}
    trials = {
        "original": (Design(), BUDGET),
        "entry": (ENTRY[entry], BUDGET),
        "exit": (EXIT[exit_rule], BUDGET),
        **sizes,
        "selected": sizes[allocation],
    }
    return {"choices": decisions, "entry": buys, "exit": sells, "allocation": weights}, trials


def passive(assets: dict[str, Asset], dates: list[str], pool: dict[str, str], fraction: str) -> dict:
    """持有对照按实际历史容量进场，不在日后补满仓位。"""
    result = evaluate(assets, dates, {d[:4]: pool for d in dates}, Setup(capital_fraction=Decimal(fraction)))
    result.pop("book")
    return result
