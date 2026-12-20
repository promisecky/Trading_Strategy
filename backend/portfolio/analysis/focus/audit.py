"""独立成交复核。以第二来源报价、整手预算和历史现金流重建每个交易日的账户权益。"""

from __future__ import annotations

from math import ceil, floor, isclose

from portfolio.analysis.focus.book import GAP, MINIMUM, Setup
from portfolio.analysis.focus.engine import Plan
from portfolio.analysis.focus.profiles import HOLD, LOT, PROFILE, Asset

TOL = 1e-5  # 元。主账为 Decimal，独立复核采用 float 累加。


def _equal(actual: float, recorded: float) -> bool:
    return isclose(actual, recorded, abs_tol=TOL, rel_tol=0)


def _check_buy(trade: dict, asset: Asset, plan: Plan, setup: Setup, prior: dict, available: float) -> float:
    c, rule, signal = trade["code"], trade["rule"], trade["signal"]
    if plan[signal[:4]].get(c) != rule or (rule != HOLD and asset.events[rule].get(signal) != "BUY"):
        raise ArithmeticError("成交缺少当年规则或入场信号")
    feature = asset.features[signal]
    price = floor(asset.bars[signal]["check_close"] * float(GAP) * 1000 + TOL) / 1000
    weight = 1 if rule == HOLD else feature.weight
    budget = min(available, prior["value"] * float(setup.capital_fraction) * weight / setup.slots)
    size = min(feature.capacity, floor((budget + TOL) / price / LOT) * LOT)
    while size > 0 and size * price + max(float(MINIMUM), size * price * float(setup.fee)) > budget + TOL:
        size -= LOT
    if size != trade["quantity"] or trade["price"] > price or size <= 0:
        raise ArithmeticError("份数、保护价或可用现金异常")
    return available - size * price - max(float(MINIMUM), size * price * float(setup.fee))


def _trade(t: dict, asset: Asset, date: str, qty: dict, plan: Plan, setup: Setup, cash: float, orders: dict) -> float:
    c = t["code"]
    bar = asset.bars[date]
    if t["price"] != bar["check_open"] or bar["check_high"] == bar["check_low"]:
        raise ArithmeticError("成交价错误或一字行情")
    if t["action"] == "BUY":
        if c in qty or c in orders["old"] or t["signal"] != orders["signal"] or "split" in bar:
            raise ArithmeticError("重复买入、信号错位或换价日买入")
        orders["available"] = _check_buy(t, asset, plan, setup, orders["prior"], orders["available"])
        qty[c] = t["quantity"]
        sign = -1
    elif t["action"] == "SELL" and t["quantity"] == qty.get(c) and t["signal"] <= orders["signal"]:
        if c in plan[t["signal"][:4]] and asset.events.get(t["rule"], {}).get(t["signal"]) != "SELL":
            raise ArithmeticError("无有效卖出信号")
        del qty[c]
        sign = 1
    else:
        raise ArithmeticError("无效卖出或持仓数量不符")
    gross = t["quantity"] * t["price"]
    fee = max(float(MINIMUM), gross * float(setup.fee))
    after = cash + sign * gross - fee
    if not _equal(fee, t["fee"]) or not _equal(after, t["cash"]) or after < -TOL:
        raise ArithmeticError("费用或交易后现金错误")
    return after


def audit(result: dict, assets: dict[str, Asset], plan: Plan, setup: Setup) -> int:
    dates = result["dates"]
    fills: dict[str, list[dict]] = {}
    for trade in result["trades"]:
        fills.setdefault(trade["date"], []).append(trade)
    if set(fills) - set(dates[setup.lag :]) or not len(dates) == len(result["ledger"]) == len(result["nav"]):
        raise ValueError("交易范围或净值长度错误")
    qty: dict[str, int] = {}
    cash = float(setup.initial)
    marks: dict[str, float] = {}
    coupons: list[tuple[str, float]] = []
    for i, (d, row) in enumerate(zip(dates, result["ledger"])):
        prior = result["ledger"][i - 1] if i else {"cash": cash, "value": cash}
        signal = dates[i - setup.lag] if i >= setup.lag else ""
        orders = {"old": set(qty), "prior": prior, "available": prior["cash"], "signal": signal}
        for c, held in qty.items():
            b = assets[c].bars.get(d, {})
            qty[c] = ceil(held * b.get("split", 1.0) - 1e-9)
            if b.get("dps"):
                coupons.append((b["pay_date"], qty[c] * b["dps"]))
        cash += sum(x for day, x in coupons if day < d)
        coupons = [(day, x) for day, x in coupons if day >= d]
        for t in fills.get(d, []):
            cash = _trade(t, assets[t["code"]], d, qty, plan, setup, cash, orders)
        for c in qty:
            if d in assets[c].bars:
                marks[c] = assets[c].bars[d]["check_close"]
        mv = sum(n * marks[c] for c, n in qty.items())
        due = sum(x for _, x in coupons)
        total = cash + mv + due
        if qty != row["units"] or len(qty) > setup.slots or len(qty) != len({PROFILE[c][1] for c in qty}):
            raise ArithmeticError("持仓或风险组异常")
        values = (
            (cash, row["cash"]),
            (due, row["receivable"]),
            (total, row["value"]),
            (mv, total * row["exposure"]),
            (total, result["nav"][i] * setup.initial),
        )
        if any(not _equal(x, y) for x, y in values):
            raise ArithmeticError(f"{d} 现金与市值不符")
    return len(dates)
