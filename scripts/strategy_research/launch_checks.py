"""成交上限、资金规模、信息延迟和上市同龄窗口。只用于归因，不能按最高收益事后选参。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from statistics import median

from decade_checks import modify, prefix
from focus import TRIO
from launch_inputs import TERMS, History, independent
from launch_metrics import run, summary
from selection import Candidates, truncate
from universe import checked_assets, overview

from portfolio.analysis.focus.continuous.execution import Assets, simulate
from portfolio.analysis.focus.continuous.launch import BREAK, EXITS, MATURE_BARS, TREND, WINDOWS, Model, supplement
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.profiles import LOT, MONTH, NATIVE, QUARTER, Asset
from portfolio.analysis.focus.refine import BUY, INCOME, SELL, TECH

SESSIONS = (1, 2, 3, 5)  # 单日成交与逐步补足
MODELS = [Model(mode, w, k) for mode in (BREAK, TREND) for w in WINDOWS for k in EXITS]
CENTRAL = [m for m in MODELS if m.stop == MONTH]
QUARTER_BREAK = Model(BREAK, QUARTER)
CUTS = ("2019-12-31", "2021-05-31", "2021-12-21", "2021-12-22", "2024-12-31", "2025-12-31")
PEER_SETUP = replace(TERMS, capital_fraction=Decimal("0.6"))  # 单只普通预算 20%
PEER_EXCLUDE = {TECH, "159781"}  # 排除研究对象与重复双创50
MATCH_STEPS = 12  # 二分反推平均仓位，仅用作事后风险拆解


def _peer(a: Asset, model: Model | None) -> dict:
    dates = list(a.bars)
    end = dates[MATURE_BARS - 1]
    period = dates[QUARTER : MATURE_BARS + 1]
    if model:
        clean = replace(a, events={NATIVE: {}})
        item = supplement(clean, NATIVE, model, end)
    else:
        item = replace(a, events={NATIVE: {period[0]: BUY, end: SELL}})
    pool = {a.code: NATIVE}
    book = simulate({a.code: item}, period, pool, PEER_SETUP, 1)
    verify(book, {a.code: item}, pool, PEER_SETUP, 1)
    return {**overview(book), "last_units": book["ledger"][-1]["units"]}


def peers(data: dict) -> dict:
    assets = checked_assets(data, Candidates(data))
    first = min(min(a.bars) for a in assets.values())
    cases: dict[str, dict] = {}
    for c, a in assets.items():
        if c in PEER_EXCLUDE or min(a.bars) == first or len(a.bars) <= MATURE_BARS:
            continue
        cases[c] = {
            "first": min(a.bars),
            "last": list(a.bars)[MATURE_BARS],
            "hold": _peer(a, None),
            **{m.name: _peer(a, m) for m in CENTRAL},
        }
    result = {}
    for k in ["hold", *(m.name for m in CENTRAL)]:
        values = [row[k]["total"] for row in cases.values()]
        result[k] = {
            "positive": sum(v > 0 for v in values),
            "median": round(median(values), 4),
            "beats_hold": sum(r[k]["total"] > r["hold"]["total"] for r in cases.values()),
        }
    return {"cases": cases, "results": result}


def _half(assets: Assets) -> Assets:
    return {
        c: replace(a, features={d: replace(f, capacity=f.capacity // (2 * LOT) * LOT) for d, f in a.features.items()})
        for c, a in assets.items()
    }


def stress(data: dict, h: History) -> dict:
    cases = {"initial_" + str(k): (h.assets, replace(TERMS, initial=k)) for k in (100_000, 500_000, 3_400_000)}
    cases.update(
        {
            "lag": (h.assets, replace(TERMS, lag=2)),
            "cost": (h.assets, replace(TERMS, fee=Decimal("0.002"))),
            "both": (h.assets, replace(TERMS, lag=2, fee=Decimal("0.002"))),
            "half": (_half(h.assets), TERMS),
        }
    )
    for mode in ("volume", "delay", "absent"):
        bars = {c: modify(seq, mode) for c, seq in data["bars"].items()}
        changed = independent(dict(data, bars=bars))
        cases[mode] = (changed.assets, TERMS)
    return {k: {str(n): summary(run(a, h.dates, n, setup)) for n in SESSIONS} for k, (a, setup) in cases.items()}


def matched(h: History, target: float) -> dict:
    result = []
    low, high = 0.0, float(TERMS.capital_fraction)
    for _ in range(MATCH_STEPS):
        mid = (low + high) / 2
        stats = summary(run(h.assets, h.dates, 3, replace(TERMS, capital_fraction=Decimal(str(mid)))))
        result.append({"fraction": mid, **stats})
        if stats["full"]["avg_use"] < target:
            low = mid
        else:
            high = mid
    return min(result, key=lambda x: abs(x["full"]["avg_use"] - target))


def prefixes(data: dict, h: History, full: dict) -> list[str]:
    results = []
    early = h.overlay(TECH, QUARTER_BREAK)
    extra = run(early, h.dates, 3)
    overlay = h.overlay(INCOME, QUARTER_BREAK, idle_only=True)
    idle = run(overlay, h.dates, 3)
    for cutoff in CUTS:
        past = independent(truncate(data, cutoff))
        for ref, a, book in [
            (overlay, past.overlay(INCOME, QUARTER_BREAK, idle_only=True), idle),
            (h.assets, past.assets, full),
            (early, past.overlay(TECH, QUARTER_BREAK), extra),
        ]:
            for c, rule in TRIO.items():
                if {d: s for d, s in ref[c].events[rule].items() if d <= cutoff} != a[c].events[rule]:
                    raise ArithmeticError("加入未来数据后改写了历史信号")
            result = run(a, past.dates, 3)
            prefix(book, result)
            if result["attempts"] != [x for x in book["attempts"] if x["signal"] <= cutoff]:
                raise ArithmeticError("分单预算被改写")
        results.append(cutoff)
    return results
