"""现金融出只计增量，不改变 ETF 交易。2020 年中有 85 日连续空仓，持仓日也有闲钱。

GC001 收盘是参考利率，无法保证该价成交。订单额先定，事后核对两个行情源，
冲突日费用照付、利息记零。2017-05-25 的一日回购实际占款五天，不能按一天计。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from math import isfinite

from portfolio.analysis.focus.book import ONE, ZERO
from portfolio.analysis.focus.refine import BUY, HIGH
from portfolio.analysis.focus.refine import LOW as ORDINARY

REGIME = "2017-05-22"  # 上交所计息新规生效日
LOT_CASH = Decimal(100_000)  # 跨年份统一十万元，避免回套后期更低门槛
COMMISSION = Decimal("0.00001")  # 假设每十万一元，另做双倍费用
CENT = Decimal("0.01")
PCT_DAYS = 36500  # 年百分数折算到实际日
CLOSE = 1
LOW = 3
BUFFER = Decimal(str(HIGH)) * 2 + Decimal(str(ORDINARY))  # 两只可放大，一只普通预算
SYMBOL = "204001"


@dataclass(frozen=True)
class Sweep:
    fraction: Decimal = ONE
    fee: Decimal = COMMISSION
    field: int = CLOSE

    def __post_init__(self) -> None:
        if not ZERO < self.fraction <= ONE or not ZERO <= self.fee < ONE or self.field not in (CLOSE, LOW):
            raise ValueError("融出设置无效")


def _valid(v: list) -> bool:
    return len(v) == 4 and all(isfinite(n) and n > 0 for n in v) and v[2] == max(v) and v[3] == min(v)


def quotes(data: dict, dates: list[str]) -> dict[str, dict]:
    if data["symbol"] != SYMBOL or data["columns"] != ["open", "close", "high", "low"]:
        raise ValueError("回购品种或报价列错误")
    if dates != sorted(set(dates)) or [row["date"] for row in data["rates"]] != dates:
        raise ValueError("GC001 与 ETF 日历不一致")
    result = {}
    for row in data["rates"]:
        x, y = row["sina"], row["tencent"]
        if not _valid(x) or (y is not None and not _valid(y)):
            raise ValueError("异常回购利率")
        status = "missing" if y is None else "ok" if x == y else "conflict"
        result[row["date"]] = {"status": status, "values": x}
    return result


def _purchases(book: dict) -> dict[str, Decimal]:
    debits: dict[str, Decimal] = defaultdict(Decimal)
    for t in book["trades"]:
        if t["action"] == BUY:
            debits[t["date"]] += Decimal(str(t["price"])) * t["quantity"] + Decimal(str(t["fee"]))
    return debits


def interest(principal: int, rate: float, first: str, last: str) -> Decimal:
    days = (date.fromisoformat(last) - date.fromisoformat(first)).days
    if days <= 0 or rate < 0 or principal < 0:
        raise ValueError("交收日期、本金或利率无效")
    return (Decimal(principal) * Decimal(str(rate)) * days / PCT_DAYS).quantize(CENT, rounding=ROUND_HALF_UP)


def _principal(cash: Decimal, spec: Sweep) -> Decimal:
    return (cash * spec.fraction // (LOT_CASH * (ONE + spec.fee))) * LOT_CASH


def post(rows: list[dict], d: str, free: Decimal, quote: dict, spec: Sweep, prior: Decimal) -> Decimal:
    """以此前两次交收日期和本次实际资金分别核算。利率不进入出借额度。"""
    due = ZERO
    if len(rows) >= 2:
        old = rows[-2]
        due = interest(old["principal"], old["rate"], rows[-1]["date"], d)
    if free < 0:
        raise ArithmeticError("融出导致 ETF 现金不足")
    principal = _principal(free, spec) if d >= REGIME else ZERO
    fee = (principal * spec.fee).quantize(CENT, rounding=ROUND_HALF_UP)
    if principal + fee > free:
        raise ArithmeticError("本金和费用超过可用余额")
    rate = quote["values"][spec.field] if quote["status"] == "ok" else 0.0
    extra = prior + due - fee
    rows.append(
        {
            "date": d,
            "principal": int(principal),
            "rate": rate,
            "status": quote["status"],
            "free": float(free),
            "fee": float(fee),
            "paid": float(due),
            "net": float(extra),
        }
    )
    return extra


@dataclass(frozen=True)
class Funding:
    rates: dict[str, dict]
    spec: Sweep
    guarded: bool = False

    def close(self, rows: list[dict], d: str, cash: Decimal, value: Decimal, trades: list[dict]) -> Decimal:
        free = cash - _purchases({"trades": trades}).get(d, ZERO)
        prior = Decimal(str(rows[-1]["net"])) if rows else ZERO
        if self.guarded:
            free -= self.locked(rows)
            if free < 0:
                raise ArithmeticError("跨日锁定本金被挪用")
            free = max(ZERO, free - value * BUFFER)
        return post(rows, d, free, self.rates[d], self.spec, prior) - prior

    def locked(self, rows: list[dict]) -> Decimal:
        return Decimal(rows[-1]["principal"]) if self.guarded and rows else ZERO


def overlay(book: dict, rates: dict[str, dict], initial: int, spec: Sweep) -> dict:
    """T+1 本金可用，净息不参与下单。T+2 交收时入息，尾部未入账不提前计提。"""
    dates = book["dates"]
    if not dates or len(dates) != len(book["ledger"]) or list(rates) != dates:
        raise ValueError("账本与回购日期错位")
    rows: list[dict] = []
    debits = _purchases(book)
    cash = Decimal(initial)
    extra = ZERO
    nav = []
    for d, mark in zip(dates, book["ledger"]):
        free = cash - debits.get(d, ZERO) + min(ZERO, extra)
        extra = post(rows, d, free, rates[d], spec, extra)
        cash = Decimal(str(mark["cash"]))
        if cash + extra < rows[-1]["principal"]:
            raise ArithmeticError("日终现金不足")
        nav.append((mark["value"] + float(extra)) / initial)
    return {"dates": dates, "nav": nav, "rows": rows}
