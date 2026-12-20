"""独立核对每日持仓损益、信号截断与数据覆盖。异常直接终止，不输出不完整排名。"""

from __future__ import annotations

from copy import deepcopy
from math import floor, isclose

from signals import CODES, CORRECTED, DAILY, HYBRID, SIZED, Signals

from portfolio.analysis.research.ledger import Terms

# 不共享 Decimal 现金账算法。以每笔现金流和收盘市值独立核算，误差限为百万分之一元。
AMOUNT_TOL = 1e-6
CHECK_MODELS = (CORRECTED, DAILY, HYBRID, "vol20", SIZED)
AUDIT_CODE = "510300"  # 有成交的基准分账户
FAULTS = (
    "omit",
    "date",
    "signal",
    "action",
    "weight",
    "quantity",
    "price",
    "cost",
    "cash",
    "units",
    "receivable",
    "exposure",
    "nav",
)


def verify_schedule(orders: list[dict], dates: list[str], fills: list[dict], terms: Terms, passive: bool) -> None:
    """从给定指令正向核对，防止账本漏掉交易后仍能自洽，或仓位被篡改。"""
    expected: list[tuple] = []
    if passive:
        expected.append((None, dates[0], "BUY", 1.0))
    else:
        pending = {o["date"]: o for o in orders}
        for signal, day in zip(dates, dates[terms.delay :]):
            order = pending.get(signal)
            if not order or (not expected and order["action"] == "SELL"):
                continue
            action = order["action"]
            weight = order.get("weight", 1.0) if action == "BUY" else 0.0
            expected.append((signal, day, action, weight))
    actual = [(f["signal"], f["date"], f["action"], f["weight"]) for f in fills]
    if expected != actual:
        raise ArithmeticError("成交遗漏、多余或与原始指令不符")


def _order(fill: dict, bar: dict, available: float, units: int, terms: Terms, dates: list[str]) -> tuple[int, float]:
    px = bar["check_open"]
    if px != fill["price"]:
        raise ArithmeticError("成交价与独立报价不符")
    if fill["signal"] is not None and dates.index(fill["date"]) - dates.index(fill["signal"]) != terms.delay:
        raise ArithmeticError("信号与成交日期不符")
    size = fill["quantity"]
    buy = fill["action"] == "BUY"

    def gross(qty: int) -> float:
        notional = qty * px
        return notional + max(notional * float(terms.fee), float(terms.minimum))

    if buy:
        limit = available * fill["weight"]
        candidate = floor((limit + AMOUNT_TOL) / px / terms.lot) * terms.lot
        while candidate > 0 and gross(candidate) > limit + AMOUNT_TOL:
            candidate -= terms.lot
        if units or candidate != size:
            raise ArithmeticError("购买力或整手约束不符")
    elif size != units:
        raise ArithmeticError("卖出数量不符")
    fee = gross(size) - size * px
    if not isclose(fee, fill["cost"], abs_tol=AMOUNT_TOL, rel_tol=0.0):
        raise ArithmeticError("费用不符")
    change = size if buy else -size
    return units + change, -change * px - fee


def verify_book(bars: list[dict], dates: list[str], book: dict, terms: Terms) -> int:
    """从成交记录重建累计净现金流和权益，股息与证券持仓分别累计。"""
    fills = {f["date"]: f for f in book["fills"]}
    if len(fills) != len(book["fills"]) or not set(fills).issubset(dates):
        raise ValueError("成交日期重复或区间外成交")
    prices = {b["date"]: b for b in bars}
    original = float(terms.capital)
    cashflow = 0.0
    qty = 0
    coupons: list[tuple[str, float]] = []
    if len(book["nav"]) != len(dates) or len(book["exposure"]) != len(dates):
        raise ValueError("净值或仓位长度不符")
    for d, nav, exposure in zip(dates, book["nav"], book["exposure"]):
        b = prices[d]
        qty = round(qty * b.get("split", 1))
        if b.get("dps"):
            coupons.append((b["pay_date"], qty * b["dps"]))
        liquid = original + cashflow + sum(x for pay, x in coupons if pay < d)
        if d in fills:
            qty, flow = _order(fills[d], b, liquid, qty, terms, dates)
            cashflow += flow
            if not isclose(liquid + flow, fills[d]["cash"], abs_tol=AMOUNT_TOL, rel_tol=0.0):
                raise ArithmeticError(f"{d} 成交后余额错误")
        balance = original + cashflow + sum(x for _, x in coupons) + qty * b["check_close"]
        if not isclose(balance, nav * original, abs_tol=AMOUNT_TOL, rel_tol=0.0):
            raise ArithmeticError(f"{d} 交易流水无法还原净值")
        if not isclose(balance * exposure, qty * b["check_close"], abs_tol=AMOUNT_TOL, rel_tol=0.0):
            raise ArithmeticError(f"{d} 持仓市值不匹配")
    outstanding = sum(x for pay, x in coupons if pay >= dates[-1])
    if qty != book["units"] or not isclose(outstanding, book["receivable"], abs_tol=AMOUNT_TOL, rel_tol=0.0):
        raise ArithmeticError("期末份额或应收股息不符")
    return len(dates)


def verify_prefixes(data: dict, full: Signals, start_date: str, end_date: str) -> int:
    """每月末从原始输入截断，重新拟合周线、计算分位注入与买卖点。"""
    calendar = full.dates
    cuts = [d for d, n in zip(calendar, calendar[1:]) if start_date <= d < end_date and d[:7] != n[:7]]
    complete = {(model, c): full.generate(c, model) for c in CODES for model in CHECK_MODELS}
    for day in cuts:
        raw = {c: [b for b in seq if b["date"] <= day] for c, seq in data["bars"].items()}
        subset = Signals(
            {
                "market": [m for m in data["market"] if m["date"] <= day],
                "ranks": [r for r in data["ranks"] if r["date"] <= day],
                "bars": raw,
                "schema": data["schema"],
            }
        )
        for (model, c), trades in complete.items():
            if subset.generate(c, model) != [t for t in trades if t["date"] <= day]:
                raise ValueError(f"{day} {c} {model} 历史信号被改写")
    return len(cuts) * len(complete)


def challenge_book(source: Signals, data: dict, case: dict, terms: Terms, model: str = SIZED) -> list[str]:
    """在真实回放副本上逐项注入错误，任一未被识别时终止整次实验。"""
    dates = case["dates"]
    orders = source.generate(AUDIT_CODE, model)
    original = case["by_code"][AUDIT_CODE]
    if not original["fills"]:
        raise ValueError("对抗测试缺少样本交易")
    for field in FAULTS:
        book = deepcopy(original)
        fill = book["fills"][0]
        if field == "omit":
            book["fills"].pop()
        elif field in ("date", "signal"):
            fill[field] = dates[-1] if fill[field] != dates[-1] else dates[0]
        elif field == "action":
            fill[field] = "SELL"
        elif field in ("units", "receivable"):
            book[field] += 1
        elif field in ("exposure", "nav"):
            book[field][0] += 0.01
        else:
            fill[field] += 1
        try:
            verify_schedule(orders, dates, book["fills"], terms, passive=False)
            verify_book(data["bars"][AUDIT_CODE], dates, book, terms)
        except ArithmeticError:
            continue
        raise ArithmeticError(f"审计漏检 {field}")
    return list(FAULTS)
