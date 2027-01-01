"""权益按登记日记录，派息日收盘才可用。以委托净额模拟日量、费用、现金和五仓约束。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from signals import BAND, SLOTS

LOT, MIN_FEE, RATE, SLIP = 100, 5.0, 0.0003, 0.0005  # 单边，模拟滑点另扣
GATE = 0.10  # 没有退出时，小额再平衡延后


def fee(amount: float) -> float:
    return round(max(MIN_FEE, amount * RATE), 2) if amount else 0.0


@dataclass
class Account:
    cash: float
    held: dict[str, int] = field(default_factory=dict)
    last: dict[str, float] = field(default_factory=dict)
    record: dict[tuple[str, str], int] = field(default_factory=dict)
    due: Counter[int] = field(default_factory=Counter)

    def value(self) -> float:
        return self.cash + sum(self.due.values()) + sum(self.last[k] * q for k, q in self.held.items())

    def opening(self, row: dict) -> None:
        for k, factor in row["splits"].items():
            if k in self.held:
                self.held[k] = int(self.held[k] * factor + 1e-7)
                self.last[k] /= factor
        for k, div, pay, register in row["dividends"]:
            qty = self.record.get((register, k), 0)
            if qty:
                self.due[pay] += round(qty * div, 2)
                self.last[k] -= div / row["splits"].get(k, 1.0)

    def close(self, i: int, row: dict) -> float:
        self.cash += self.due.pop(i, 0.0)
        for k, q in self.held.items():
            self.last[k] = row["features"][k][0] or self.last[k]
            self.record[row["date"], k] = q
        if self.cash < -0.001 or len(self.held) > SLOTS or any(q <= 0 for q in self.held.values()):
            raise ValueError("invalid account")
        return self.value()

    def fill(self, k: str, qty: int, price: float, slip: float) -> int:
        if not price or not qty:
            return 0
        if qty > 0:
            if k not in self.held and len(self.held) >= SLOTS:
                return 0
            qty = min(qty // LOT, int(self.cash / price / LOT)) * LOT
            while qty and qty * price * (1 + slip) + fee(qty * price) > self.cash:
                qty -= LOT
            if not qty:
                return 0
        elif -qty > self.held.get(k, 0):
            raise ValueError("oversell")
        amount = abs(qty) * price
        self.cash -= qty * price + fee(amount) + amount * slip
        self.held[k] = self.held.get(k, 0) + qty
        if self.held[k]:
            self.last[k] = price
        else:
            del self.held[k]
        return qty


def marks(rows: list[dict], i: int, keys: set[str]) -> dict[str, float]:
    row = rows[i]
    dividends = {k: d for k, d, _, _ in row["dividends"]}
    result = {}
    for k in keys:
        depth = 3 if k in row["splits"] else 1
        for t in range(i - 1, max(-1, i - depth - 1), -1):
            px = rows[t]["features"].get(k, [0])[0]
            if px:
                result[k] = (px - dividends.get(k, 0)) / row["splits"].get(k, 1.0)
                break
    return result


def orders(book: Account, weights: dict[str, float], prices: dict[str, float], prev: dict) -> list[tuple[str, int]]:
    nav = book.cash + sum(book.due.values()) + sum(q * prices.get(k, book.last[k]) for k, q in book.held.items())
    plan = []
    for k in sorted(book.held.keys() | weights.keys()):
        if k not in prices:
            continue
        px = prices[k]
        qty = book.held.get(k, 0)
        w = weights.get(k, 0.0)
        if w > 0 and abs(w - qty * px / nav) < BAND:
            continue
        desired = int(nav * w / px / LOT) * LOT
        delta = desired - qty
        q = int(delta / LOT) * LOT if desired else delta
        if q:
            plan.append((k, q))
    if not book.held.keys() - weights.keys() and sum(abs(q) * prices[k] for k, q in plan) < GATE * book.value():
        return []

    def priority(pair: tuple[str, int]) -> tuple:
        k, q = pair
        amount = abs(q) * prices[k]
        easy = min(1.0, prev[k][2] / amount) if q > 0 else 0.0
        return q > 0, -easy, -amount, k

    return sorted(plan, key=priority)
