"""现金起步账户。模拟和回单分别建账，禁止复用卖款或把未成交的目标当持仓。"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

LOT = 100
TICK = Decimal("0.001")
CENT = Decimal("0.01")
ZERO = Decimal(0)
MIN_FEE = Decimal(5)
MAX_SHARES = 1000000  # 单笔模拟上限，超额留到下一次排单
RETRY = 3
TOLERANCE = Decimal("0.00001")
Row = dict[str, Any]


def decimal(x: object) -> Decimal:
    v = Decimal(str(x))
    if not v.is_finite():
        raise ValueError("金额与价格必须是有限数值")
    return v


def money(v: Decimal) -> Decimal:
    return v.quantize(CENT, ROUND_HALF_UP)


def fee(value: Decimal, rate: Decimal) -> Decimal:
    return money(max(MIN_FEE, value * rate))


@dataclass
class Book:
    cash: Decimal
    shares: dict[str, int] = field(default_factory=dict)
    marks: dict[str, Decimal] = field(default_factory=dict)
    fills: list[Row] = field(default_factory=list)
    curve: list[Row] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def value(self) -> Decimal:
        return self.cash + sum(q * self.marks[c] for c, q in self.shares.items())

    def trade(self, day: str, c: str, q: int, price: Decimal, cost: Decimal, why: str) -> None:
        units = self.shares.get(c, 0) + q
        cash = self.cash - money(price * q) - cost
        if not q or units < 0 or cash < 0 or cost < 0 or price <= 0:
            raise ValueError(f"{day} {c} 回单份额、价格或现金不足，请核对成交顺序和费用")
        self.cash = cash
        if units:
            self.shares[c] = units
            self.marks[c] = price
        else:
            self.shares.pop(c, None)
        self.fills.append(
            {
                "date": day,
                "code": c,
                "qty": q,
                "price": float(price),
                "fee": float(cost),
                "amount": float(money(abs(q) * price)),
                "cash": float(self.cash),
                "reason": why,
            }
        )

    def mark(self, d: str, bars: dict[str, Row]) -> None:
        for c in self.shares:
            if valid(bars.get(c)):
                self.marks[c] = decimal(bars[c]["raw_close"])
            else:
                self.notes.append(f"{d} {c} 缺有效原价，沿用上次估值")
        self.curve.append({"date": d, "value": float(self.value()), "cash": float(self.cash)})


def valid(bar: Row | None) -> bool:
    return bool(bar and (bar.get("raw_close") or 0) > 0 and (bar.get("volume") or 0) > 0)


def limit_price(price: Decimal, buy: bool, gap: Decimal) -> Decimal:
    return (price * (1 + gap if buy else 1 - gap)).quantize(TICK, ROUND_FLOOR if buy else ROUND_CEILING)


def affordable(cash: Decimal, price: Decimal, rate: Decimal) -> int:
    if cash <= MIN_FEE:
        return 0
    q = min(MAX_SHARES, int(cash / (price * LOT)) * LOT)
    while q and q * price + fee(q * price, rate) > cash:
        q -= LOT
    return q


def requests(book: Book, bars: dict[str, Row], targets: Row, rate: Decimal, gap: Decimal, reason: str) -> list[Row]:
    """按原始价格与当前真实现金预留。按缺口比例分配，最小佣金也进预算。"""
    wishes = []
    value = book.value()
    for c in sorted(targets.keys() | book.shares.keys()):
        if not valid(bars.get(c)):
            raise ValueError(f"{c} 缺少未复权价格或成交量")
        p = decimal(bars[c]["raw_close"])
        w = decimal(targets.get(c, 0))
        current = book.shares.get(c, 0)
        delta = value * w - p * current
        cap = limit_price(p, delta > 0, gap)
        if cap <= 0:
            raise ValueError("限价无效")
        wishes.append((c, p, w, current, delta, cap))
    total = sum((max(ZERO, t[4]) for t in wishes), ZERO)
    ratio = min(decimal(1), book.cash / total) if total else ZERO
    rows = []
    for c, p, w, held, diff, limit in wishes:
        if diff > 0:
            qty = affordable(diff * ratio, limit, rate)
        else:
            qty = -min(MAX_SHARES, held if not w else int(-diff / (LOT * p)) * LOT)
        amt = money(limit * abs(qty))
        cost = fee(amt, rate) if qty else ZERO
        why = reason
        if not qty and diff > 0:
            why += " · 现金或目标差额不足一手"
        rows.append(
            {
                "code": c,
                "close": float(p),
                "target": float(w),
                "held": held,
                "qty": qty,
                "limit": float(limit),
                "amount": float(amt),
                "fee": float(cost),
                "reason": why,
                "weight": float(p * held / value) if value else 0,
            }
        )
    if sum((decimal(t["amount"]) + decimal(t["fee"]) for t in rows if t["qty"] > 0), ZERO) > book.cash:
        raise ArithmeticError("买入预留超过现金")
    return sorted(rows, key=lambda t: t["qty"] >= 0)
