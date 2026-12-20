"""冻结信号日目标，逐日执行。2020-09-30 小盘限量 145400 份，原预算未用完。

每次排单使用上次收盘已有的现金。新买点若只因成交容量未买够，最多续单数日；
分单不得抬价、扩大股数或复用卖款，卖单优先，剩余卖单一直等待可成交的开盘。
每个品种只启用一条规则，无正常开盘价时不成交。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal

from portfolio.analysis.focus.book import GAP, MINIMUM, ONE, TICK, ZERO, Book, Holding, Setup
from portfolio.analysis.focus.continuous.sweep import Funding
from portfolio.analysis.focus.engine import _mark
from portfolio.analysis.focus.profiles import LOT, Asset
from portfolio.analysis.focus.refine import BUY, SELL

Assets = dict[str, Asset]
Pool = dict[str, str]


@dataclass
class Target:
    origin: str
    limit: Decimal
    remaining: int
    cash: Decimal
    expires: int


@dataclass(frozen=True)
class Ticket:
    code: str
    side: str
    origin: str
    quote: str
    units: int
    limit: Decimal = ZERO


@dataclass
class State:
    book: Book
    setup: Setup
    sessions: int
    economical: bool = False
    gap: Decimal = GAP
    locked: Decimal = ZERO
    active: dict[str, Target] = field(default_factory=dict)
    attempts: list[dict] = field(default_factory=list)


def _limit(a: Asset, d: str, gap: Decimal) -> Decimal:
    return (Decimal(str(a.bars[d]["close"])) * gap).quantize(TICK, rounding=ROUND_FLOOR)


def _afford(cash: Decimal, limit: Decimal, fee: Decimal) -> int:
    available = min(cash - MINIMUM, cash / (ONE + fee))
    return max(0, int(available // (limit * LOT)) * LOT)


def _buy(state: State, a: Asset, d: str, i: int, free: Decimal, fresh: bool) -> tuple[Ticket | None, Decimal]:
    c = a.code
    setup = state.setup
    f = a.features[d]
    limit = _limit(a, d, state.gap)
    if fresh:
        cap = state.book.value() * Decimal(str(f.weight)) * setup.capital_fraction / setup.slots
        budget = min(free, cap)
        units = _afford(budget, limit, setup.fee)
        state.active[c] = Target(d, limit, units, budget, i + state.sessions - 1)
        state.attempts.append(
            {"code": c, "signal": d, "budget": float(budget), "capacity": f.capacity, "target": units}
        )
    target = state.active[c]
    price = min(limit, target.limit)
    q = min(target.remaining, f.capacity, _afford(min(free, target.cash), price, setup.fee))
    if q < 0 or q % LOT:
        raise ValueError("无效的买入手数")
    # 首笔仍执行。续单按排单时的限价计算，金额不足以摊薄最低费用时停止。
    costly = (
        state.economical
        and not fresh
        and (price * q * setup.fee < MINIMUM or target.limit * a.features[target.origin].capacity * setup.fee < MINIMUM)
    )
    if not q or i > target.expires or costly:
        del state.active[c]
        return None, free
    cost = price * q
    return Ticket(c, BUY, target.origin, d, q, price), free - cost - max(cost * setup.fee, MINIMUM)


def _queue(state: State, assets: Assets, pool: Pool, d: str, i: int) -> list[Ticket]:
    book = state.book
    free = book.cash - state.locked
    pending = []
    candidates = []
    for c, rule in pool.items():
        a = assets[c]
        signal = a.events[rule].get(d)
        h = book.holdings.get(c)
        if h and signal == SELL:
            h.sell_signal = h.sell_signal or d
            state.active.pop(c, None)
        if d not in a.features:
            continue
        f = a.features[d]
        if h and h.sell_signal:
            qty = min(h.units, f.capacity)
            if qty:
                pending.append(Ticket(c, SELL, h.sell_signal, d, qty))
        elif c in state.active or (not h and signal == BUY):
            candidates.append((-f.strength, c))
    for _, c in sorted(candidates):
        order, free = _buy(state, assets[c], d, i, free, c not in state.active)
        if order:
            pending.append(order)
    return pending


def _update(state: State, t: Ticket, net: Decimal, px: Decimal, rule: str) -> None:
    holdings = state.book.holdings
    if t.side == BUY:
        target = state.active[t.code]
        target.cash -= net
        target.remaining -= t.units
        if target.cash < 0 or target.remaining < 0:
            raise ArithmeticError("续单超出原始预算或目标数量")
        if not target.remaining:
            del state.active[t.code]
        if t.code not in holdings:
            holdings[t.code] = Holding(rule, 0, px)
        holdings[t.code].units += t.units
    else:
        holdings[t.code].units -= t.units
        if holdings[t.code].units == 0:
            del holdings[t.code]


def _fill(state: State, t: Ticket, a: Asset, day: str, rule: str, sequence: int) -> None:
    book = state.book
    b = a.bars.get(day)
    buy = t.side == BUY
    meta = {
        "date": day,
        "code": t.code,
        "action": t.side,
        "signal": t.origin,
        "quote": t.quote,
        "limit": float(t.limit),
        "quantity": t.units,
        "rule": rule,
        "sequence": sequence,
    }
    if b is None or b.get("no_open") or b["high"] == b["low"] or "split" in b or (buy and b["open"] > float(t.limit)):
        book.missed.append(meta)
        if buy:
            state.active.pop(t.code, None)
        return
    px = Decimal(str(b["open"]))
    gross = px * t.units
    fee = max(gross * state.setup.fee, MINIMUM)
    book.cash += (-gross if buy else gross) - fee
    _update(state, t, gross + fee, px, rule)
    book.trades.append({**meta, "price": float(px), "fee": float(fee), "cash": float(book.cash)})


def simulate(
    assets: Assets,
    dates: list[str],
    pool: Pool,
    setup: Setup,
    sessions: int,
    *,
    economical: bool = False,
    funding: Funding | None = None,
    gap: Decimal = GAP,  # 压力测试只改前收上浮倍数，预算与真实下单共用
) -> dict:
    """sessions 包括首笔，1 为买入不续单的双边限量对照。"""
    if not dates or dates != sorted(set(dates)) or sessions < 1 or len(pool) > setup.slots:
        raise ValueError("日期、组合或分单数无效")
    book = Book(Decimal(setup.initial))
    if not gap.is_finite() or gap < ONE:
        raise ValueError("买入上浮倍数必须有限且不低于一")
    state = State(book, setup, sessions, economical, gap)
    ledger = []
    sweep: list[dict] = []
    if funding and list(funding.rates) != dates:
        raise ValueError("回购交易日历错误")
    pending: list[Ticket] = []
    for i, day in enumerate(dates):
        cash, value, first = book.cash, book.value(), len(book.trades)
        book.settle(assets, day)
        for n, t in enumerate(pending):
            _fill(state, t, assets[t.code], day, pool[t.code], n)
        if funding:
            book.cash += funding.close(sweep, day, cash, value, book.trades[first:])
            state.locked = funding.locked(sweep)
            if book.cash < state.locked:
                raise ArithmeticError("回购已占用 ETF 预留资金")
        ledger.append(_mark(book, assets, day))
        pos = i + 1 - setup.lag
        pending = _queue(state, assets, pool, dates[pos], pos) if pos >= 0 else []
    return {
        **({"sweep": sweep} if funding else {}),
        "dates": dates,
        "ledger": ledger,
        "nav": [row["value"] / setup.initial for row in ledger],
        "trades": book.trades,
        "missed": book.missed,
        "attempts": state.attempts,
        "pending": [{**vars(t), "limit": float(t.limit)} for t in pending],
    }
