"""按日调度候选。年度池在上年收盘后冻结，卖出优先，新买点只能用上次收盘的空位。"""

from __future__ import annotations

from decimal import Decimal

from portfolio.analysis.focus.book import ZERO, Book, Order, Setup, reserve
from portfolio.analysis.focus.profiles import HOLD, PROFILE, Asset

Plan = dict[str, dict[str, str]]


def _sells(book: Book, assets: dict[str, Asset], chosen: dict[str, str], signal: str) -> list[Order]:
    pending = []
    for c, h in book.holdings.items():
        if c not in chosen or (h.rule != HOLD and assets[c].events[h.rule].get(signal) == "SELL"):
            h.sell_signal = h.sell_signal or signal
        if h.sell_signal:
            pending.append(Order(c, h.rule, h.sell_signal, "SELL", h.units))
    return pending


def decide(book: Book, assets: dict[str, Asset], chosen: dict[str, str], signal: str, setup: Setup) -> list[Order]:
    """只用信号日及此前信息排队。原持仓出池清仓，仍在池内时沿用开仓规则至退出。"""
    pending = _sells(book, assets, chosen, signal)
    capacity = setup.slots - len(book.holdings)
    busy = {PROFILE[c][1] for c in book.holdings}
    remaining = book.cash
    choices = []
    for c, rule in chosen.items():
        a = assets[c]
        if signal not in a.features or c in book.holdings:
            continue
        if rule == HOLD or a.events[rule].get(signal) == "BUY":
            choices.append((-a.features[signal].strength, c))
    for _, c in sorted(choices):
        if capacity == 0:
            break
        group = PROFILE[c][1]
        if group in busy:
            continue
        rule = chosen[c]
        weight = Decimal(1) if rule == HOLD else Decimal(str(assets[c].features[signal].weight))
        budget = min(remaining, book.value() * weight * setup.capital_fraction / setup.slots)
        order, cost = reserve(assets[c], rule, signal, budget, setup)
        if order:
            remaining -= cost
            capacity -= 1
            busy.add(group)
            pending.append(order)
    return pending


def _mark(book: Book, assets: dict[str, Asset], day: str) -> dict:
    for c, h in book.holdings.items():
        if day in assets[c].bars:
            h.close = Decimal(str(assets[c].bars[day]["close"]))
    value = book.value()
    coupons = sum(book.dividends.values(), ZERO)
    if value <= 0 or book.cash < 0:
        raise ArithmeticError("日终权益不合法")
    return {
        "value": float(value),
        "cash": float(book.cash),
        "receivable": float(coupons),
        "exposure": float((value - book.cash - coupons) / value),
        "units": {c: h.units for c, h in book.holdings.items()},
    }


def run_book(assets: dict[str, Asset], dates: list[str], plan: Plan, setup: Setup) -> dict:
    """压力时延模拟信号晚到，仍只可动用下单前一收盘的存量现金。"""
    if not dates or sorted(set(dates)) != dates:
        raise ValueError("日历缺失或错序")
    book = Book(Decimal(setup.initial))
    ledger = []
    pending: list[Order] = []
    for i, day in enumerate(dates):
        book.settle(assets, day)
        for order in pending:
            book.fill(order, assets[order.code].bars.get(day), day, setup)
        ledger.append(_mark(book, assets, day))
        index = i + 1 - setup.lag
        if index >= 0:
            signal = dates[index]
            pending = decide(book, assets, plan[signal[:4]], signal, setup)
    return {
        "dates": dates,
        "nav": [v["value"] / setup.initial for v in ledger],
        "ledger": ledger,
        "trades": book.trades,
        "missed": book.missed,
        "pending": [{**vars(o), "limit": float(o.limit)} for o in pending],
    }
