"""收益按交收归属。ETF 资金不使用融出利息。计算本金无法在下一开盘使用时的历史缺口。"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

from launch_inputs import TERMS
from launch_metrics import interval
from study import metrics

from portfolio.analysis.focus.continuous.sweep import COMMISSION, LOW, REGIME, Sweep, overlay, quotes
from portfolio.analysis.focus.continuous.sweep_audit import audit_sweep
from portfolio.analysis.focus.refine import BUY

DIGEST_CASH = "edf7f6a1380b62c8a5d363ef04f48ad37f4d41e5e2ab75e6a8611fd059baf293"
OPTIONS = {
    "close": Sweep(),
    "low": Sweep(field=LOW),
    "half": Sweep(fraction=Decimal("0.5")),
    "double_cost": Sweep(fee=COMMISSION * 2),
}
INITIAL = TERMS.initial


def idle_book(dates: list[str]) -> dict:
    return {
        "dates": dates,
        "trades": [],
        "nav": [1.0] * len(dates),
        "ledger": [{"cash": INITIAL, "value": INITIAL, "units": {}, "exposure": 0.0} for _ in dates],
    }


def _blocked(book: dict, rows: list[dict]) -> dict:
    """若上一笔本金直到 T+2 才可用，今天 ETF 买单可能有缺口。不开虚拟借款。"""
    index = {d: i for i, d in enumerate(book["dates"])}
    debit: dict[int, float] = {}
    for t in book["trades"]:
        if t["action"] == BUY:
            i = index[t["date"]]
            debit[i] = debit.get(i, 0.0) + t["price"] * t["quantity"] + t["fee"]
    gaps = []
    for i, amt in debit.items():
        free = book["ledger"][i - 1]["cash"] + min(0, rows[i - 1]["net"]) - rows[i - 1]["principal"]
        if amt > free:
            gaps.append({"date": rows[i]["date"], "short": round(amt - free, 2)})
    return {"blocked": len(gaps), "max_gap": max((x["short"] for x in gaps), default=0), "shortages": gaps}


def _annual(book: dict, layer: dict) -> dict:
    year_end = {}
    combo = {**book, "nav": layer["nav"]}
    for i, d in enumerate(book["dates"]):
        year_end[d[:4]] = i
    prior = 0.0
    annual = {}
    for year, i in year_end.items():
        now = layer["rows"][i]["net"]
        segment = interval(combo, year, year + "-12-31", calendar=True)
        annual[year] = {"net": round(now - prior, 2), "total": segment["total"], "mdd": segment["mdd"]}
        prior = now
    return annual


def enrich(book: dict, source: dict, spec: Sweep, detail: bool = False) -> dict:
    dates = book["dates"]
    rates = quotes(source, dates)
    layer = overlay(book, rates, INITIAL, spec)
    checked = audit_sweep(book, source, INITIAL, spec, layer)
    rows = layer["rows"]
    later = interval({**book, "nav": layer["nav"]}, "2022", calendar=True)
    result = {
        "checked": checked,
        "full": metrics(layer["nav"], dates),
        "later_cagr": later["cagr"],
        "net": rows[-1]["net"],
        "fees": round(sum(r["fee"] for r in rows), 2),
        "days": sum(r["principal"] > 0 for r in rows),
        "avg_principal": round(sum(r["principal"] for r in rows) / sum(d >= REGIME for d in dates), 2),
        "annual": _annual(book, layer),
        **_blocked(book, rows),
    }
    if detail:
        result["layer"] = layer
    return result


def cash_cases(books: dict, source: dict) -> dict:
    dates = books["base"]["dates"]
    rates = quotes(source, dates)
    universe = {**books, "cash_only": idle_book(dates)}
    diagnostics = {
        k: Counter(r["status"] for d, r in rates.items() if d >= start)
        for k, start in [("whole", dates[0]), ("active", REGIME)]
    }
    return {
        "rates": diagnostics,
        "accounts": {
            key: {k: enrich(b, source, spec, k == "close") for k, spec in OPTIONS.items()}
            for key, b in universe.items()
        },
    }
