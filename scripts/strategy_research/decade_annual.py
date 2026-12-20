"""科创过滤窗口的递进复演。逐年只用上一年末以前的截断输入，同分优先全部保留。"""

from __future__ import annotations

from dataclasses import replace

from decade_design import ENTRY, UPPER, pick, replay
from decade_inputs import history
from focus import START_LONG, TRIO, compare
from selection import truncate
from shortlist import BUDGET, rounds
from study import paired
from universe import SPECIAL

from portfolio.analysis.focus.profiles import NATIVE, Asset
from portfolio.analysis.focus.refine import MUTUAL, TECH, Design, adjust


def train(data: dict, dates: list[str], year: str) -> dict:
    cutoff = max(d for d in dates if d[:4] < year)
    prior, past, _ = history(truncate(data, cutoff))
    if past[-1] != cutoff or any(max(a.bars) > cutoff for a in prior.values()):
        raise ArithmeticError("年度研究越界")
    scores = {k: replay(prior, past, (s, BUDGET), SPECIAL) for k, s in ENTRY.items()}
    winner, _ = pick(scores)
    return {"end": cutoff, "winner": winner, "scores": {k: r["score"] for k, r in scores.items()}}


def walk(data: dict, assets: dict[str, Asset], dates: list[str]) -> dict:
    sample = [d for d in dates if d >= START_LONG]
    years = sorted({d[:4] for d in sample})
    choices = {y: train(data, dates, y) for y in years}
    tuned = assets.copy()
    a = assets[TECH]
    events = a.events.copy()
    plan = {}
    for y in years:
        name = choices[y]["winner"]
        events[name] = adjust(assets, dates, ENTRY[name])[TECH].events[NATIVE]
        plan[y] = {**TRIO, TECH: name}
    tuned[TECH] = replace(a, events=events)
    # 原持仓在跨年后仍由原信号的卖点平仓，年间不清算。
    standard = dict.fromkeys(years, TRIO)
    dynamic = Design(budget=MUTUAL)
    results = {
        "original": compare(assets, sample, standard, BUDGET, True),
        "rolling": compare(tuned, sample, plan, BUDGET, True),
        "original30": compare(assets, sample, standard, UPPER, True),
        "rolling30": compare(tuned, sample, plan, UPPER, True),
        "original_dynamic": compare(adjust(assets, dates, dynamic), sample, standard, UPPER, True),
        "rolling_dynamic": compare(adjust(tuned, dates, dynamic), sample, plan, UPPER, True),
    }
    for item in results.values():
        item["rounds"] = rounds(assets, item["base"]["book"])
    nav = {k: value["base"]["book"]["nav"] for k, value in results.items()}
    intervals = {f"rolling{tag}": paired(nav[f"rolling{tag}"], nav[f"original{tag}"]) for tag in ("", "30", "_dynamic")}
    intervals["budget"] = paired(nav["rolling_dynamic"], nav["rolling30"])
    return {"choices": choices, **results, "intervals": intervals}
