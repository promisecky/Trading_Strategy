"""追加的复投账本。融出手续费当天扣，利息到交收后进入下一轮预算，不重复计算本金。"""

from __future__ import annotations

from dataclasses import replace

from focus import TRIO
from launch_inputs import TERMS
from launch_metrics import interval, post_events, summary
from resilience_cash import OPTIONS
from resilience_timing import CAPITALS, PRESSURE, STAGED

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.attribution import attribute, cycles
from portfolio.analysis.focus.continuous.execution import Assets, simulate
from portfolio.analysis.focus.continuous.sweep import Funding, Sweep, quotes
from portfolio.analysis.focus.continuous.sweep_audit import audit_sweep
from portfolio.analysis.focus.continuous.verify import verify


def funded(
    assets: Assets,
    dates: list[str],
    source: dict,
    spec: Sweep,
    guarded: bool,
    terms: Setup = TERMS,
    *,
    economical: bool = False,
) -> dict:
    funding = Funding(quotes(source, dates), spec, guarded)
    book = simulate(assets, dates, TRIO, terms, STAGED, funding=funding, economical=economical)
    verify(book, assets, TRIO, terms, STAGED, guarded=guarded, economical=economical)
    audit_sweep(book, source, terms.initial, spec, {**book, "rows": book["sweep"]}, guarded=guarded)
    return book


def _report(book: dict, a: Assets, ref: dict, detail: bool) -> dict:
    rows = book["sweep"]
    ledger = [{**r, "value": r["value"] - x["net"]} for r, x in zip(book["ledger"], rows)]
    pnl = attribute({**book, "ledger": ledger}, a, TERMS.initial)
    periods = cycles(book, a, pnl)
    gains = book["ledger"][-1]["value"] - ref["ledger"][-1]["value"]
    margin = min(r["cash"] - x["principal"] for r, x in zip(book["ledger"], rows))
    result = {
        **summary(book),
        "net": rows[-1]["net"],
        "min_free": round(margin, 2),
        "increment": round(gains, 2),
        "etf_increment": round(gains - rows[-1]["net"], 2),
        "same_later": post_events(ref) == post_events(book),
    }
    if detail:
        annual = {
            year: interval(book, year, year + "-12-31", calendar=True)
            for year in sorted({d[:4] for d in book["dates"]})
        }
        result.update(book=book, cycles=periods, annual=annual)
    return result


def _size_cases(assets: Assets, dates: list[str], source: dict) -> dict:
    result: dict = {}
    for amount in CAPITALS:
        terms = replace(TERMS, initial=amount)
        result[str(amount)] = {
            key: summary(funded(assets, dates, source, OPTIONS[key], False, terms, economical=True))
            for key in ("low", "close")
        }
    return result


def cash_benchmark(assets: Assets, dates: list[str], source: dict) -> dict:
    """复投版只融出现金的对照，复用相同约束，所有 ETF 信号置空。"""
    flat = {c: replace(a, events={TRIO[c]: {}}) for c, a in assets.items()}
    return {k: summary(funded(flat, dates, source, spec, False)) for k, spec in OPTIONS.items()}


def rolling(assets: dict[str, Assets], cases: dict, source: dict) -> dict:
    result: dict = {}
    result["cash_only"] = cash_benchmark(assets["base"], cases["base"]["book"]["dates"], source)
    for key in ("base", "wait_1", "wait_2"):
        a = assets[key]
        ref = cases[key]["book"]
        result[key] = {"adaptive": _size_cases(a, ref["dates"], source)}
        adaptive = funded(a, ref["dates"], source, OPTIONS["close"], False, economical=True)
        result[key]["adaptive_close"] = _report(adaptive, a, ref, True)
        for guarded in (False, True):
            for variant, spec in OPTIONS.items():
                label = ("guarded_" if guarded else "roll_") + variant
                book = funded(a, ref["dates"], source, spec, guarded)
                result[key][label] = _report(book, a, ref, variant == "close")
            high = funded(a, ref["dates"], source, OPTIONS["double_cost"], guarded, PRESSURE)
            result[key]["guarded_stress" if guarded else "roll_stress"] = summary(high)
    return result
