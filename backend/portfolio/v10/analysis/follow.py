"""同一条策略时间轴，两套独立账户。2020-10-09 的小盘成交不应进入 11 月新账。
只在开户日收盘后开始排队。模拟按次日开盘执行，核对账必须等到用户确认整天的委托。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from portfolio.analysis.focus.book import ZERO, Book
from portfolio.analysis.focus.continuous.execution import State, Ticket, _fill, _queue, _update
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.history import BOND
from portfolio.analysis.focus.engine import _mark
from portfolio.analysis.focus.profiles import LOT
from portfolio.analysis.focus.refine import BUY
from portfolio.v10.analysis.credit import extend_budget
from portfolio.v10.analysis.leader import PAIR, independent, prepare
from portfolio.v10.analysis.model import SESSIONS, TERMS, Replay
from portfolio.v10.analysis.r32 import Candidate
from portfolio.v10.analysis.report import reason


@dataclass(frozen=True)
class Receipt:
    date: str
    code: str
    side: str
    origin: str
    ordered: int
    quantity: int
    price: Decimal
    fee: Decimal


def _expected(r: Replay, t: Ticket, day: str) -> dict:
    bar = r.assets[t.code].bars.get(day, {})
    return {
        "date": day,
        "code": t.code,
        "side": t.side,
        "origin": t.origin,
        "quote": t.quote,
        "ordered": t.units,
        "limit": float(t.limit),
        "low": bar.get("low"),
        "high": bar.get("high"),
        "open": bar.get("open"),
        "reason": reason(r, t.code, t.origin, t.side),
    }


def _validate(x: Receipt, ref: dict) -> None:
    if any(getattr(x, key) != ref[key] for key in ("date", "code", "side", "origin", "ordered")):
        raise ValueError("回单与原计划不符，请按日期、代码、方向和计划份数重新核对")
    if not x.price.is_finite() or not x.fee.is_finite() or min(x.price, x.fee) < ZERO:
        raise ValueError("价格和费用须为非负有限数")
    if not 0 <= x.quantity <= x.ordered or (x.quantity % LOT and (x.side == BUY or x.quantity != x.ordered)):
        raise ValueError("成交份数不得超过委托，买入须为整手，卖出零头须一次卖完")
    if not x.quantity:
        if x.price or x.fee:
            raise ValueError("未成交时价格和费用必须为零")
        return
    if not ref["low"] or not Decimal(str(ref["low"])) <= x.price <= Decimal(str(ref["high"])):
        raise ValueError("成交均价超出当日未复权行情范围")
    if x.side == BUY and x.price > Decimal(str(ref["limit"])):
        raise ValueError("买入超过策略保护价，请核对原限价单")
    if x.fee >= x.price * x.quantity:
        raise ValueError("费用不应达到整笔成交金额")


def _apply(state: State, t: Ticket, x: Receipt, meta: dict, free: Decimal) -> Decimal:
    _validate(x, meta)
    buy = t.side == BUY
    book = state.book
    if not x.quantity:
        if buy:
            state.active.pop(t.code, None)
        book.missed.append({**meta, "quantity": t.units})
        return free
    gross = x.quantity * x.price
    cost = gross + x.fee
    if buy:
        if cost > min(free, state.active[t.code].cash):
            raise ValueError("本次实际支出超过可用现金或剩余预算，不能预支同日卖款")
        free -= cost
    book.cash += -cost if buy else gross - x.fee
    _update(state, replace(t, units=x.quantity), cost, x.price, meta["rule"])
    book.trades.append(
        {**meta, "quantity": x.quantity, "price": float(x.price), "fee": float(x.fee), "cash": float(book.cash)}
    )
    return free


def _fill_day(
    state: State,
    r: Replay,
    day: str,
    pending: list[Ticket],
    orders: list[dict],
    receipts: list[Receipt] | None,
    cursor: int,
) -> int:
    free = state.book.cash
    state.book.settle(r.assets, day)
    for j, t in enumerate(pending):
        if receipts is None:
            _fill(state, t, r.assets[t.code], day, r.pool[t.code], j)
            continue
        if cursor >= len(receipts):
            raise ValueError("请完整核对当天全部委托")
        meta = {**orders[j], "signal": t.origin, "action": t.side, "rule": r.pool[t.code], "sequence": j}
        free = _apply(state, t, receipts[cursor], meta, free)
        cursor += 1
    return cursor


def _expire_targets(state: State, index: int) -> None:
    """2018-07-17 末次开盘成交后，残量不应再阻断收盘追加。expires 是最后允许排单的序号。"""
    for code, target in list(state.active.items()):
        if index > target.expires:
            del state.active[code]


def _recorded(
    r: Replay, days: list[str], receipts: list[Receipt] | None, expiry_after: str | None
) -> tuple[dict, list[dict]]:
    state = State(Book(Decimal(r.initial)), replace(TERMS, initial=r.initial), SESSIONS, economical=True)
    book = state.book
    pending: list[Ticket] = []
    awaiting: list[dict] = []
    ledger = []
    credits: list[dict] = []
    cursor = 0
    released: set[str] = set()
    for i, day in enumerate(days):
        orders = [_expected(r, t, day) for t in pending] if receipts is not None else []
        if orders and receipts is not None and cursor == len(receipts):
            awaiting = orders
            break
        prior, first = book.value(), len(book.trades)
        cursor = _fill_day(state, r, day, pending, orders, receipts, cursor)
        if isinstance(r, Candidate):
            extend_budget(state, r, pending, book.trades[first:], prior, i, credits)
            if expiry_after is not None and day > expiry_after:
                _expire_targets(state, i)
        ledger.append(_mark(book, r.assets, day))
        prepare(r, state, day, released)
        pending = _queue(state, r.assets, r.pool, day, i)
        for t in pending:
            if t.code.endswith("+"):
                c = t.code[:-1]
                total = sum(o.units for o in pending if o.code.rstrip("+") == c)
                if total > r.assets[c].features[day].capacity or any(o.side != t.side for o in pending if o.code == c):
                    raise ArithmeticError("同一标的委托冲突或超出容量")
    if receipts is not None and cursor != len(receipts):
        raise ValueError("存在重复、未到期或无对应委托的回单")
    return {
        **({"releases": credits} if isinstance(r, Candidate) else {}),
        "dates": days[: len(ledger)],
        "ledger": ledger,
        "nav": [row["value"] / r.initial for row in ledger],
        "trades": book.trades,
        "missed": book.missed,
        "attempts": state.attempts,
        "pending": [{**vars(t), "limit": float(t.limit)} for t in pending],
    }, awaiting


def follow(
    r: Replay, start_date: str, budget: int, receipts: list[Receipt] | None = None, *, expiry_after: str | None = ""
) -> tuple[Replay, list[dict]]:
    """None 表示纯模拟。空回单列表会暂停核对。expiry_after 为空串时全程修正，None 保持旧账。"""
    if type(budget) is not int or budget <= 0 or start_date not in r.book["dates"]:
        raise ValueError("请选择已覆盖的收盘交易日和正整数预算")
    days = r.book["dates"][r.book["dates"].index(start_date) :]
    r = independent(replace(r, initial=budget))
    b, awaiting = _recorded(r, days, receipts, expiry_after)
    setup = replace(TERMS, initial=budget)
    if receipts is None:
        verify(
            b,
            r.assets,
            r.pool,
            setup,
            SESSIONS,
            economical=True,
            release=(BOND, tuple(PAIR)) if isinstance(r, Candidate) else None,
        )
        return replace(r, book=b), []
    # 暂停时只分析已确认区间，避免将后续波段、十日回撤算到更早的账户中。
    end = b["dates"][-1]
    assets = {c: replace(a, bars={d: bar for d, bar in a.bars.items() if d <= end}) for c, a in r.assets.items()}
    return replace(r, book=b, assets=assets), awaiting
