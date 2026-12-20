"""以逐笔 ETF 流水和第二报价源独立重算现金增量，验证扣费、交收跨度和未到期处理。"""

from __future__ import annotations

from datetime import date
from math import floor, isclose

from portfolio.analysis.focus.audit import TOL
from portfolio.analysis.focus.continuous.sweep import BUFFER, LOT_CASH, REGIME, Sweep
from portfolio.analysis.focus.refine import BUY


def _check(x: float, y: float) -> None:
    if not isclose(x, y, abs_tol=TOL, rel_tol=0):
        raise ArithmeticError(f"回购资金复核失败 {x} / {y}")


def _settled(rows: list[dict], i: int) -> float:
    if i < 2:
        return 0.0
    issued = rows[i - 2]
    days = (date.fromisoformat(rows[i]["date"]) - date.fromisoformat(rows[i - 1]["date"])).days
    cents = issued["principal"] * issued["rate"] * days / 365
    return floor(cents + 0.5 + 1e-8) / 100


def _free(ledger: list[dict], rows: list[dict], i: int, initial: int, spent: float, guarded: bool) -> float:
    cash = (ledger[i - 1]["cash"] if i else initial) - spent
    if not guarded:
        return cash
    after = cash - (rows[i - 1]["principal"] if i else 0)
    if after < -TOL:
        raise ArithmeticError("ETF 挪用未解锁资金")
    return max(0, after - float(BUFFER) * (ledger[i - 1]["value"] if i else initial))


def audit_sweep(book: dict, source: dict, initial: int, spec: Sweep, result: dict, *, guarded: bool = False) -> int:
    ledger = book["ledger"]
    reinvest = "sweep" in book
    dates = book["dates"]
    rows = result["rows"]
    for x in (ledger, rows, result["nav"], source["rates"]):
        if len(x) != len(dates):
            raise ArithmeticError("回购日账长度异常")
    buys: dict[str, float] = {}
    for t in book["trades"]:
        if t["action"] == BUY:
            buys[t["date"]] = buys.get(t["date"], 0.0) + t["price"] * t["quantity"] + t["fee"]
    extra = 0.0
    lot = int(LOT_CASH)
    for i, (d, row, rate) in enumerate(zip(dates, rows, source["rates"])):
        if not (d == row["date"] == rate["date"] == result["dates"][i]):
            raise ArithmeticError("交收日期不符")
        cash = _free(ledger, rows, i, initial, buys.get(d, 0.0), guarded) + (0 if reinvest else min(0, extra))
        _check(cash, row["free"])
        unit = lot + float(spec.fee) * lot
        size = lot * floor((cash * float(spec.fraction) + TOL) / unit) if d >= REGIME else 0
        _check(size, row["principal"])
        p = rate["tencent"]
        status = "missing" if p is None else "conflict" if p != rate["sina"] else "ok"
        if status != row["status"] or size < 0:
            raise ArithmeticError("回购报价来源异常")
        _check(p[spec.field] if status == "ok" else 0, row["rate"])
        fee = floor(size * float(spec.fee) * 100 + 0.5 + 1e-8) / 100
        paid = _settled(rows, i)
        _check(fee, row["fee"])
        _check(paid, row["paid"])
        extra += paid - fee
        _check(extra, row["net"])
        _check((ledger[i]["value"] + (0 if reinvest else extra)) / initial, result["nav"][i])
    return len(rows)
