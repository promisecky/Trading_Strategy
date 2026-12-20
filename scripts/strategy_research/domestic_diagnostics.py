"""相关性只用于事后诊断。逐日比较相同账户基准，分清额外资产损益与核心订单变化。"""

from __future__ import annotations

from math import isclose, sqrt
from statistics import fmean, stdev

from focus import TRIO
from launch_inputs import TERMS
from launch_metrics import interval, summary
from study import metrics, paired

from portfolio.analysis.focus.continuous.attribution import attribute, cycles
from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.domestic.history import FUNDS, US
from portfolio.analysis.focus.domestic.policy import NAV_LAG, deviation
from portfolio.analysis.focus.profiles import YEAR
from portfolio.analysis.focus.refine import BUY
from portfolio.analysis.research.prices import continuous

# 收盘估值偏离压力情景，未卖出的境内标普500按滞后净值与场内价孰低结算。
WORST = 0.05


def _corr(x: list[float], y: list[float]) -> float:
    a, b = fmean(x), fmean(y)
    return round(sum((i - a) * (j - b) for i, j in zip(x, y)) / ((len(x) - 1) * stdev(x) * stdev(y)), 4)


def risk(assets: Assets, dates: list[str], base: dict) -> dict:
    px = {c: {b["date"]: b["close"] for b in continuous(list(a.bars.values()))} for c, a in assets.items()}
    result = {}
    nav = dict(zip(dates, base["nav"]))
    for c in FUNDS:
        idx = [(x, y) for x, y in zip(dates, dates[1:]) if x in px[c] and y in px[c]]
        changes = [px[c][y] / px[c][x] - 1 for x, y in idx]
        core = [nav[y] / nav[x] - 1 for x, y in idx]
        bottom = sorted(range(len(idx)), key=lambda i: core[i])[: int(WORST * len(idx))]
        corr = {}
        for k in TRIO:
            common = [(x, y) for x, y in idx if x in px[k] and y in px[k]]
            corr[k] = _corr(*[[px[t][y] / px[t][x] - 1 for x, y in common] for t in (k, c)])
        result[c] = {
            "core": _corr(changes, core),
            "funds": corr,
            "vol": round(100 * stdev(changes) * sqrt(YEAR), 3),
            "tail_avg": round(100 * fmean(changes[i] for i in bottom), 4),
            "tail_days": len(bottom),
        }
    return result


def _drift(book: dict, assets: Assets) -> dict:
    marks: dict = {}
    path = []
    for d, row in zip(book["dates"], book["ledger"]):
        for c in assets.keys() & set(FUNDS):
            if d in assets[c].bars:
                marks[c] = assets[c].bars[d]["close"]
        extra = sum(row["units"].get(c, 0) * price for c, price in marks.items())
        path.append(extra / row["value"])
    return {
        "average": round(fmean(path) * 100, 3),
        "max": round(max(path) * 100, 3),
        "peak": book["dates"][path.index(max(path))],
        "min_cash": round(min(r["cash"] for r in book["ledger"]), 2),
    }


def _first_fills(book: dict) -> dict:
    fills: dict = {}
    for t in book["trades"]:
        if t["code"] in TRIO and t["action"] == BUY:
            fills.setdefault((t["code"], t["signal"]), t["date"])
    return fills


def _terminal(book: dict, assets: Assets, source: dict) -> dict:
    n = book["ledger"][-1]["units"].get(US, 0)
    if not n:
        return {}
    a = assets[US]
    q = list(a.bars)
    d = q[-1]
    close = a.bars[d]["close"]
    gap = deviation(source["funds"][US], q, len(q) - 1, close, NAV_LAG)
    haircut = n * close * max(0, 1 - 1 / (1 + gap["gap"])) if gap["gap"] is not None else None
    if haircut is None:
        return gap
    path = book["nav"][:-1] + [book["nav"][-1] - haircut / TERMS.initial]
    return {**gap, "units": n, "haircut": round(haircut, 2), "after": metrics(path, book["dates"])}


def audit_result(book: dict, a: Assets, source: dict, ref: dict, evidence: dict) -> dict:
    daily = attribute(book, a, TERMS.initial)
    periods = cycles(book, a, daily)
    final = book["ledger"][-1]["value"]
    if not isclose(sum(r["profit"] for r in periods) + TERMS.initial, final, abs_tol=1e-5, rel_tol=0):
        raise ArithmeticError("分轮损益汇总错位")
    dates = book["dates"]
    years = {}
    for year in sorted({d[:4] for d in dates}):
        part = interval(book, year, year + "-12-31", calendar=True)
        part.pop("hold_days")
        part["profit"] = {c: round(sum(r["pnl"][c] for r in daily if r["date"].startswith(year)), 2) for c in a}
        years[year] = part
    before, after = _first_fills(ref), _first_fills(book)
    extra = sum(r["profit"] for r in periods if r["code"] in FUNDS)
    changed = final - ref["ledger"][-1]["value"] - extra
    return {
        **summary(book),
        "drift": _drift(book, a),
        "terminal": _terminal(book, a, source),
        "changed_buys": [(c, d, t, after.get((c, d))) for (c, d), t in before.items() if after.get((c, d)) != t],
        "first_period": interval(book, dates[0], "2021-12-31"),
        "annual": years,
        "added_pnl": round(extra, 2),
        "core_delta": round(changed, 2),
        "cycles": periods,
        "evidence": evidence,
        "interval": paired(book["nav"], ref["nav"]),
        "book": book,
    }
