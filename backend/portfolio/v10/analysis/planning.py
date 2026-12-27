"""次日预案。2026-07-31 高开越过保护价，历史委托不能当作今日补买依据。
模拟使用引擎最后的排单。自有账户从已核对的可用现金和实际持仓独立排单，不复制历史仓位。
"""

from __future__ import annotations

from decimal import Decimal

from portfolio.analysis.focus.book import MINIMUM, ZERO, Book, Holding
from portfolio.analysis.focus.continuous.execution import State, _queue
from portfolio.analysis.focus.domestic.history import BOND, GOLD
from portfolio.analysis.focus.profiles import MONTH
from portfolio.analysis.focus.refine import BUY, SELL
from portfolio.v10.analysis.explain import signal_detail, sizing
from portfolio.v10.analysis.inputs import ANNOUNCED
from portfolio.v10.analysis.model import MAX_TICKET, NAMES, SESSIONS, TERMS, Replay
from portfolio.v10.analysis.r32 import Candidate
from portfolio.v10.analysis.report import reason
from portfolio.v10.analysis.watch import observation

PERCENT = 100


def _personal(r: Replay, day: str, cash: Decimal, units: dict[str, int]) -> tuple[dict, list[dict]]:
    if (
        not cash.is_finite()
        or cash < ZERO
        or set(units) != set(NAMES)
        or any(type(n) != int or n < 0 for n in units.values())
    ):
        raise ValueError("请完整填写可用现金和五只基金的持有份数")
    account = Book(cash)
    for c, n in units.items():
        if n:
            account.holdings[c] = Holding(r.pool[c], n, Decimal(str(r.assets[c].bars[day]["close"])))
    if account.value() <= ZERO:
        raise ValueError("账户资产必须大于零")
    state = State(account, TERMS, SESSIONS, economical=True)
    tickets = _queue(state, r.assets, r.pool, day, len(r.book["dates"]) - 1)
    return {"cash": float(cash), "value": float(account.value()), "units": units}, [vars(t) for t in tickets]


def _row(r: Replay, c: str, account: dict, order: dict | None, personal: bool) -> dict:
    d = r.book["dates"][-1]
    a = r.assets[c]
    n = account["units"].get(c, 0)
    px = a.bars[d]["close"]
    f = a.features[d]
    weight = a.features[order["origin"]].weight if order and order["side"] == BUY else f.weight
    if isinstance(r, Candidate) and c == BOND and not (order and order["side"] == BUY):
        weight = 0.0
    side = order["side"] if order else ("HOLD" if n else "WAIT")
    q = min(order["units"], MAX_TICKET) if order else 0
    limit = Decimal(str(order["limit"])) if side == BUY and order else None
    amount = (limit or Decimal(str(px))) * q
    cost = amount + max(MINIMUM, amount * TERMS.fee) if limit else ZERO
    target = n + (q if side == BUY else -q)
    text = reason(r, c, order["origin"], side) if order else _idle(r, c, n, d)
    if order and order["units"] > q:
        text += " · 超单笔上限，仅列首笔"
    if personal and not order and bool(n) != bool(r.book["ledger"][-1]["units"].get(c)):
        side = "CHECK"
        text = "与模拟持仓不同，请核对历史成交"
    if personal and not order and any(o["code"] == c for o in r.book["pending"]):
        side = "CHECK"
        text = "模拟有待执行委托，请核对原单与剩余数量"
    return {
        "code": c,
        "side": side,
        "quantity": q,
        "held": n,
        "close": px,
        "price": float(limit) if limit else None,
        "origin": order["origin"] if order else None,
        "reserve": float(cost),
        "budget": PERCENT * weight / TERMS.slots if not c.endswith("+") or order else 0.0,
        "capacity": f.capacity,
        "current": PERCENT * n * px / account["value"],
        "target": PERCENT * target * px / account["value"],
        "reason": text,
        "observation": observation(r, c),
        "amount": float(amount),
        "fee": float(max(MINIMUM, amount * TERMS.fee)) if q else 0.0,
        "details": [signal_detail(r, c, order["origin"], side)] if order else [],
    }


def _idle(r: Replay, c: str, n: int, d: str) -> str:
    signal = r.assets[c].events[r.pool[c]].get(d)
    if signal == BUY and not n:
        return "存在买点，可用现金或容量不足一手"
    if signal == SELL and n:
        return "有卖出信号，请核对可卖数量和成交容量"
    if isinstance(r, Candidate) and c == BOND:
        return "等待宽基主仓许可，触发后卖出" if n else "未触发新的国债防守委托"
    if c in (GOLD, BOND):
        return "维持原仓，等待定期检查" if n else "未触发新的定期买单"
    return "未触发退出" if n else "无新入场信号"


def plan(r: Replay, clock: dict, cash: Decimal | None = None, units: dict[str, int] | None = None) -> dict:
    d = r.book["dates"][-1]
    blocked = clock["blocked"]
    if d != clock["expected"]:
        blocked = "尚未补齐最近交易日的行情、成交额或滞后数据"
    base = {
        **clock,
        "blocked": blocked,
        "asof": d,
        "personal": cash is not None,
        "rows": [],
        "review_in": (-r.calendar.index(d) - 1) % MONTH,
        "events": [
            {"code": c, "date": ex, "dps": v, "pay": pay}
            for c, (ex, v, pay) in ANNOUNCED.items()
            if ex > d and c in r.pool
        ],
    }
    if blocked:
        return base
    if cash is not None:
        account, orders = _personal(r, d, cash, units or {})
    else:
        account, orders = r.book["ledger"][-1], r.book["pending"]
    by_code = {x["code"]: x for x in orders}
    rows = [_row(r, c, account, by_code.get(c), cash is not None) for c in dict.fromkeys([*by_code, *r.pool])]
    for x in rows:
        if x["origin"] and cash is None:
            x["details"].append(sizing(r, x["code"], x["origin"], d, x["side"] == BUY))
    reserved = sum(x["reserve"] for x in rows)
    if reserved > account["cash"] + 0.001:
        raise ArithmeticError("买单超出可用现金")
    return {**base, "rows": rows, "value": account["value"], "cash": account["cash"], "reserved": reserved}
