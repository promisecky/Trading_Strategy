"""收盘后才知道目标。2015-04-13 的旧价退出不能假装能在当日成交。
原价缺失时跳过，预留仅用排单现金，三个开盘内按剩余差额重算。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal

from .ledger import LOT, RETRY, TICK, Book, Row, decimal, fee, money, requests, valid
from .market import Snapshot, bars

VOL_RATIO = Decimal("0.01")  # 前日成交量的 1%，原数据按手
PRICE_BREAK = Decimal("0.25")  # 无法解释的跳变，要求复核拆合份额
REASONS = {"attack": "进攻 · 排名选入与留仓缓冲", "defense": "防御 · 防守篮子与国债", "cash": "退回现金"}


@dataclass
class Route:
    target: Row = field(default_factory=dict)
    origin: str = ""
    left: int = 0
    reason: str = ""
    blocked: str = ""

    def step(self, s: Snapshot, d: str, join: bool) -> None:
        self.left = max(0, self.left - 1)
        state = s.states[d]
        if state["data_status"] != "ok":
            self.left = 0
            self.blocked = f"{d} 正式结果降级，等待下一次完整调仓"
            return
        if not state["is_rebalance"] and not join:
            return
        self.left = 0
        try:
            self.target = s.target(d)
        except ValueError as err:
            self.blocked = str(err)
            return
        self.left = RETRY
        self.origin = d
        self.reason = ("起步对齐 · " if join and not state["is_rebalance"] else "") + REASONS[state["state"]]
        self.blocked = ""


def usable_open(b: Row) -> bool:
    return bool(
        all((b.get(k) or 0) > 0 for k in ("low", "high", "open", "close"))
        and b["low"] <= b["open"] <= b["high"]
        and b["low"] < b["high"]
    )


def fill(book: Book, orders: list[Row], d: str, quotes: dict, rate: Decimal) -> None:
    """开盘价代理由未复权收盘和同日复权价差反推，保守拒绝一字、跳空及缺价。"""
    for t in orders:
        c = t["code"]
        q = t["qty"]
        if not q:
            continue
        b = quotes.get(c)
        if not b or not valid(b) or not usable_open(b):
            book.notes.append(f"{d} {c} 无可用开盘或一字行情")
            continue
        p = (decimal(b["raw_close"]) + decimal(b["open"]) - decimal(b["close"])).quantize(TICK)
        if p <= 0 or abs(p / decimal(t["close"]) - 1) > PRICE_BREAK or (p - decimal(t["limit"])) * q > 0:
            book.notes.append(f"{d} {c} 开盘越限或价格异常")
            continue
        book.trade(d, c, q, p, fee(p * abs(q), rate), t["reason"])


def order(book: Book, quotes: dict, route: Route, rate: Decimal, gap: Decimal) -> list[Row]:
    if not route.left:
        return []
    rows = requests(book, quotes, route.target, rate, gap, route.reason)
    for r in rows:
        cap = int(decimal(quotes[r["code"]]["volume"]) * VOL_RATIO) * LOT
        q = r["qty"]
        if abs(q) > cap:
            r["qty"] = cap if q > 0 else -cap
            amt = decimal(r["limit"]) * cap
            r.update(amount=float(amt), fee=float(fee(amt, rate)) if cap else 0, reason=r["reason"] + " · 成交量限额")
        r["reason"] += f" · {route.origin} 第{RETRY + 1 - route.left}次核对"
    return rows


def actions(s: Snapshot, d: str, book: Book, manual: bool) -> set[str]:
    codes = set()
    for event in s.actions.get(d, []):
        code = event["code"]
        codes.add(code)
        if code not in book.shares:
            continue
        if not manual and event["kind"] == "cash_dividend" and event["offset"] < 0:
            book.cash += money(-decimal(event["offset"]) * book.shares[code])
            book.notes.append(f"{d} {code} 模拟分红按除息日计入，到账日可能不同")
        else:
            book.notes.append(f"{d} {code} 权益事件，请核对实际份额与现金")
    return codes


def record(book: Book, d: str, quotes: dict, entries: list[Row]) -> None:
    for t in entries:
        c = t["code"]
        if t["kind"] == "cash":
            book.cash += decimal(t["amount"])
            if book.cash < 0:
                raise ValueError(f"{d} 现金调整导致透支")
        elif t["kind"] == "split":
            if c not in book.shares:
                raise ValueError(f"{d} 折算前没有持仓")
            book.shares[c] = t["qty"]
        else:
            book.trade(d, c, t["qty"], decimal(t["price"]), decimal(t["fee"]), "确认回单")
        if c in book.shares and not valid(quotes.get(c)):
            book.notes.append(f"{d} {c} 回单当日缺少有效行情")


@dataclass
class Session:
    sim: Book
    real: Book
    route: Route = field(default_factory=Route)
    queue: list[Row] = field(default_factory=list)
    quotes: dict[str, Row] = field(default_factory=dict)


def replay(
    c: sqlite3.Connection, s: Snapshot, budget: Decimal, rate: Decimal, gap: Decimal, join: bool, receipts: dict
) -> Session:
    acc = Session(Book(budget), Book(budget))
    route = acc.route
    for i, d in enumerate(s.dates):
        manual = receipts.get(d, [])
        prev = set(route.target)
        route.step(s, d, i == 0 and join)
        codes = prev | set(route.target) | acc.sim.shares.keys() | acc.real.shares.keys() | {t["code"] for t in manual}
        quotes = acc.quotes = bars(c, d, codes | {t["code"] for t in s.positions.get(d, [])})
        skip = actions(s, d, acc.sim, False)
        actions(s, d, acc.real, True)
        if any(t["code"] in skip and t["qty"] for t in acc.queue):
            acc.sim.notes.append(f"{d} 权益事件相关订单暂停")
        fill(acc.sim, [t for t in acc.queue if t["code"] not in skip], d, quotes, rate)
        record(acc.real, d, quotes, manual)
        for book in (acc.sim, acc.real):
            book.mark(d, quotes)
        acc.queue = []
        if route.blocked and s.states[d]["is_rebalance"]:
            acc.sim.notes.append(route.blocked)
        if route.left:
            try:
                acc.queue = order(acc.sim, quotes, route, rate, gap)
            except ValueError as err:
                acc.sim.notes.append(f"{d} {err}，本次整篮暂缓")
    return acc
