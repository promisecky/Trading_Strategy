"""跟投台只读查询。官方当收盘毛回放、次日开盘模拟和已确认回单严格分账。"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, StrictInt

from .ledger import LOT, ZERO, Book, Row, decimal, valid
from .market import Snapshot, snapshot
from .replay import Session, order, replay


class Receipt(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    day: date
    code: str = ""
    kind: Literal["fill", "cash", "split"] = "fill"
    qty: StrictInt = 0
    price: float = Field(default=0, ge=0, le=100000)
    fee: float = Field(default=0, ge=0, le=1000000)
    amount: float = Field(default=0, ge=-100000000, le=100000000)


class Request(BaseModel):
    start_date: date
    capital: float = Field(default=1000000, ge=100, le=100000000)
    fee_bp: float = Field(default=5, ge=0, le=100)
    limit_pct: float = Field(default=2, ge=0, le=5)
    join: bool = False
    verified: date | None = None
    receipts: list[Receipt] = Field(default_factory=list, max_length=5000)


def group(req: Request, s: Snapshot) -> dict[str, list[Row]]:
    ids: set[str] = set()
    days = set(s.dates)
    out: dict[str, list[Row]] = defaultdict(list)
    for t in req.receipts:
        d = t.day.isoformat()
        if d not in days or t.id in ids:
            raise ValueError("回单编号重复或日期不在账户交易日内")
        ids.add(t.id)
        if t.kind != "cash" and (not t.code.isdigit() or len(t.code) != 6 or t.code not in s.names):
            raise ValueError("请填写已收录的六位 ETF 代码")
        if t.kind == "fill" and (not t.qty or t.price <= 0 or t.qty > 0 and t.qty % LOT):
            raise ValueError("成交价、数量必须有效，买入须为整手")
        if abs(t.qty) > 1000000000 or (t.kind == "split" and t.qty <= 0):
            raise ValueError("成交或折算数量异常")
        if t.kind == "cash" and not t.amount:
            raise ValueError("现金调整不能为零")
        out[d].append(
            {"kind": t.kind, "qty": t.qty, "price": t.price, "fee": t.fee, "code": t.code, "amount": t.amount}
        )
    return out


def summary(curve: list[Row], initial: float) -> Row:
    peak = initial
    worst = 0.0
    years: dict[str, float] = {}
    for t in curve:
        v = t["value"]
        peak = max(peak, v)
        t["drawdown"] = v / peak - 1
        t["ret"] = v / initial - 1
        worst = min(worst, t["drawdown"])
        years[t["date"][:4]] = v
    total = curve[-1]["value"] / initial
    n = (date.fromisoformat(curve[-1]["date"]) - date.fromisoformat(curve[0]["date"])).days
    # 短账户不外推年化
    annual = total ** (365.25 / n) - 1 if n >= 365 else None
    annual_rows = []
    last = initial
    for year, v in years.items():
        annual_rows.append({"year": year, "ret": v / last - 1 if last else None})
        last = v
    return {
        "value": curve[-1]["value"],
        "total": total - 1,
        "dd": worst,
        "annual": annual,
        "curve": curve,
        "years": annual_rows,
    }


def describe(b: Book, initial: float) -> Row:
    assets = [
        {"code": c, "qty": q, "price": float(b.marks[c]), "amount": float(q * b.marks[c])} for c, q in b.shares.items()
    ]
    return {
        **summary(b.curve, initial),
        "holdings": assets,
        "cash": float(b.cash),
        "fills": b.fills,
        "issues": b.notes[-20:],
        "count": len(b.notes),
    }


def plan(s: Snapshot, a: Session, r: Request) -> Row:
    end = s.dates[-1]
    errors = list(s.issues)
    if not r.verified or r.verified.isoformat() != end:
        errors.append("请核对现金与实际持仓，确认回单已记至最新收盘")
    try:
        s.target(end)
    except ValueError as err:
        errors.append(str(err))
    if a.route.blocked:
        errors.append(a.route.blocked)
    codes = (
        set(a.real.shares)
        | (set(a.route.target) if a.route.left else set())
        | {v["code"] for v in s.positions.get(end, [])}
    )
    for code in sorted(codes):
        b = a.quotes.get(code)
        if not b or not valid(b):
            continue
        p = decimal(b["raw_close"])
        if p != p.quantize(decimal("0.001")) or b.get("high") == b.get("low") or not b.get("close"):
            errors.append(f"{code} 价格精度或成交范围异常")
        elif abs(p - decimal(b["close"])) > decimal("0.001"):
            errors.append(f"{code} 最新复权与原价不一致，请复核除权")
    if any(not valid(a.quotes.get(code)) for code in codes):
        errors.append("持仓或目标缺未复权收盘或有效成交量")
    for event in s.actions.get(s.upcoming or "", []):
        if event["code"] in codes:
            errors.append("下一交易日有除权事件，请核对后再排单")
    rows = []
    if not errors:
        rows = order(a.real, a.quotes, a.route, decimal(r.fee_bp) / 10000, decimal(r.limit_pct) / 100)
    reserve = sum((decimal(v["amount"]) + decimal(v["fee"]) for v in rows if v["qty"] > 0), ZERO)
    return {
        "errors": errors,
        "orders": rows,
        "reserve": float(reserve),
        "remaining": float(a.real.cash - reserve),
        "origin": a.route.origin,
        "left": a.route.left,
        "next_day": s.upcoming,
    }


def query(c: sqlite3.Connection, r: Request, now: datetime) -> Row:
    s = snapshot(c, r.start_date.isoformat(), now)
    end = s.dates[-1]
    st = s.states[end]
    a = replay(c, s, decimal(r.capital), decimal(r.fee_bp) / 10000, decimal(r.limit_pct) / 100, r.join, group(r, s))
    first = s.states[s.dates[0]]["nav_start"]
    if not first:
        raise ValueError("官方基准净值缺失")
    official = summary([{"date": d, "value": r.capital * s.states[d]["nav"] / first} for d in s.dates], r.capital)
    real = describe(a.real, r.capital)
    sim = describe(a.sim, r.capital)
    codes = {t["code"] for account in (real, sim) for key in ("holdings", "fills") for t in account[key]}
    codes.update(t["code"] for t in s.positions.get(end, []))
    codes.update(a.route.target)
    facts = {
        key: st[key]
        for key in (
            "state",
            "reason",
            "is_rebalance",
            "breadth60",
            "up_ratio_ma10",
            "hs300_close",
            "hs300_ma250",
            "overlay_exposure",
            "rule_version",
            "data_status",
        )
    }
    instructions = annotate(c, s, a, r)
    return {
        "start": s.dates[0],
        "end": end,
        "first": next(iter(s.states)),
        "state": facts,
        "targets": s.positions.get(end, []),
        "names": {k: s.names.get(k, k) for k in codes},
        "official": official,
        "sim": sim,
        "real": real,
        "plan": instructions,
    }


def annotate(c: sqlite3.Connection, s: Snapshot, a: Session, r: Request) -> Row:
    instructions = plan(s, a, r)
    if instructions["orders"]:
        origin = a.route.origin
        side = s.states[origin]["state"]
        ranks = {
            v[0]: v[1]
            for v in c.execute("SELECT code,rank FROM ranking_daily WHERE strategy=? AND signal_date=?", (side, origin))
        }
        for row in instructions["orders"]:
            rank = ranks.get(row["code"])
            if not row["target"]:
                explain = "移出组合"
            elif row["qty"] < 0:
                explain = "超过目标，减持"
            elif row["held"]:
                explain = "已持有，核对差额"
            else:
                explain = "加入目标篮子"
            if rank:
                explain += f"，当日排名 {rank}"
            row["reason"] = explain + " · " + row["reason"]
    return instructions
