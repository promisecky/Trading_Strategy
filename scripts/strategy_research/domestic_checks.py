"""滚动开户、申赎延迟、流动性、去除收益最好一年和定期决策相位的反例。"""

from __future__ import annotations

from dataclasses import replace

from decade_checks import prefix
from domestic_plans import Plan, Tape, run
from launch_inputs import TERMS, independent
from resilience_timing import CAPITALS, PRESSURE, delay_map
from selection import truncate
from study import metrics

from portfolio.analysis.focus.continuous.arrival import postpone
from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.domestic.history import US, prepare_funds
from portfolio.analysis.focus.profiles import LOT, MONTH

CHECK = (
    "base",
    "gold_20_0",
    "gold_10_200",
    "gold_20_200",
    "pair_bond_200",
    "pair_money_200",
    "bond_20_0",
    "money_20_0",
    "us_20_0",
    "us_20_200",
    "replace_200",
)
PHASES = ("gold_10_200", "gold_20_200", "pair_bond_200", "us_20_200")
CUTS = ("2018-08-17", "2022-03-29", "2022-03-30", "2024-12-17", "2025-12-31", "2026-09-18")
OPEN_YEARS = range(2018, 2026)


def _half(assets: Assets) -> Assets:
    return {
        c: replace(a, features={d: replace(f, capacity=f.capacity // (2 * LOT) * LOT) for d, f in a.features.items()})
        for c, a in assets.items()
    }


def pressure(tape: Tape, pool: dict[str, Plan]) -> dict:
    a, _ = postpone(tape.core, tape.dates, delay_map(tape.dates))
    thin = replace(tape, core=_half(tape.core), additions=_half(tape.additions))
    alt = replace(tape, additions=prepare_funds(tape.source, tape.dates, alternate=True))
    cases = {
        "half": (thin, TERMS),
        "cost": (tape, PRESSURE),
        "delay": (replace(tape, core=a), TERMS),
        "quotes": (alt, TERMS),
        "late": (tape, replace(TERMS, lag=2)),
    }
    for initial in CAPITALS:
        if initial != TERMS.initial:
            cases[str(initial)] = (tape, replace(TERMS, initial=initial))
    out: dict = {}
    for name, (sample, setup) in cases.items():
        out[name] = {}
        for key in CHECK:
            b, _, _ = run(sample, pool[key], setup)
            out[name][key] = metrics(b["nav"], b["dates"])
    return out


def phases(tape: Tape, pool: dict[str, Plan]) -> dict:
    result: dict = {}
    for name in PHASES:
        result[name] = []
        p = pool[name]
        for i in range(MONTH):
            plan = replace(p, extras=tuple(replace(x, offset=i) for x in p.extras))
            b, _, _ = run(tape, plan)
            result[name].append(metrics(b["nav"], b["dates"]))
    return result


def starts(tape: Tape, pool: dict[str, Plan]) -> dict:
    results = {}
    for year in OPEN_YEARS:
        days = [d for d in tape.dates if int(d[:4]) >= year]
        sample = replace(tape, dates=days)
        results[str(year)] = {k: metrics(run(sample, pool[k])[0]["nav"], days) for k in CHECK}
    return results


def cut_source(source: dict, end_date: str) -> dict:
    funds = {}
    for c, f in source["funds"].items():
        item = dict(
            f,
            quotes=[q for q in f["quotes"] if q["date"] <= end_date],
            events=[x for x in f["events"] if x["ex"] <= end_date],
        )
        if c == US:
            item.update(
                nav={d: v for d, v in f["nav"].items() if d <= end_date},
                warnings=[x for x in f["warnings"] if x[0] <= end_date],
            )
        funds[c] = item
    return dict(source, funds=funds, end=end_date)


def cutoffs(data: dict, source: dict, pool: dict[str, Plan], full: dict) -> list[str]:
    results = []
    for d in CUTS:
        h = independent(truncate(data, d))
        subset = cut_source(source, d)
        sample = Tape(h.assets, prepare_funds(subset, h.dates), subset, h.dates)
        for key in ("pair_bond_200", "pair_money_200", "us_20_200", "us_20_0", "gold_10_200"):
            b, _, proof = run(sample, pool[key])
            prefix(full[key]["book"], b)
            for c, rows in proof.items():
                if rows != [r for r in full[key]["evidence"][c] if r["date"] <= d]:
                    raise ArithmeticError("未到期的跨境净值影响历史决定")
        results.append(d)
    return results


def omit_peak(rows: dict) -> dict:
    """删除优势最大的自然年。只分解相对财富，不伪造平仓或取消交易。"""
    base = rows["base"]["annual"]
    result = {}
    for key in CHECK[1:]:
        ratios = {y: (100 + v["total"]) / (100 + base[y]["total"]) for y, v in rows[key]["annual"].items()}
        best = max(ratios, key=lambda y: ratios[y])
        wealth = 1.0
        for year, growth in ratios.items():
            if year != best:
                wealth *= growth
        result[key] = {
            "peak": best,
            "relative_ex_peak": round(100 * (wealth - 1), 3),
            "beats": sum(r > 1 for r in ratios.values()),
        }
    return result
