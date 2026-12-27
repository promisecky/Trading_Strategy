"""用第二来源报价和浮点流水重建分单账户。实付与上限预留两套余额分别核验。"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from math import ceil, floor, isclose

from portfolio.analysis.focus.audit import TOL
from portfolio.analysis.focus.book import GAP, MINIMUM, Setup
from portfolio.analysis.focus.continuous.execution import Assets, Pool
from portfolio.analysis.focus.continuous.verify_budget import _audit_credits, _quantity, _restore
from portfolio.analysis.focus.profiles import Asset
from portfolio.analysis.focus.refine import BUY, SELL


def _same(x: float, y: float) -> None:
    if not isclose(x, y, rel_tol=0, abs_tol=TOL):
        raise ArithmeticError(f"独立分单复核失败 {x} / {y}")


def _price(a: Asset, day: str, gap: float) -> float:
    return floor(a.bars[day]["check_close"] * gap * 1000 + TOL) / 1000


def _buy(t: dict, a: Asset, setup: Setup, sessions: int, prior: dict, targets: dict) -> None:
    signal, q, code = t["signal"], t["quote"], t["code"]
    if q == signal:
        if code in prior["old"]:
            raise ArithmeticError("原仓位重复开仓")
        budget = min(prior["free"], prior["value"] * a.features[q].weight * float(setup.capital_fraction) / setup.slots)
        targets[code] = {
            "cash": budget,
            "remaining": _quantity(budget, _price(a, q, prior["gap"]), setup),
            "origin": signal,
        }
    ticket = targets[code]
    if ticket["origin"] != signal or prior["age"] >= sessions or (q != signal and code not in prior["old"]):
        raise ArithmeticError("续单来源或期限异常")
    limit = min(_price(a, q, prior["gap"]), _price(a, signal, prior["gap"]))
    _same(t["limit"], limit)
    allowed = _quantity(min(ticket["cash"], prior["free"]), limit, setup)
    if t["price"] > limit or t["quantity"] != min(a.features[q].capacity, ticket["remaining"], allowed):
        raise ArithmeticError("续单价格或成交量不符")
    cost = t["quantity"] * limit
    if prior["economical"] and signal != q:
        notionals = (cost, a.features[signal].capacity * _price(a, signal, prior["gap"]))
        if min(notionals) * float(setup.fee) + TOL < float(MINIMUM):
            raise ArithmeticError("续买未达最低佣金对应金额")
    prior["free"] -= cost + max(float(MINIMUM), cost * float(setup.fee))
    _restore(t, a, ticket, prior, setup)
    ticket["remaining"] -= t["quantity"]
    ticket["cash"] -= t["quantity"] * t["price"] + t["fee"]


def _verify_trade(t: dict, a: Asset, setup: Setup, prior: dict, qty: dict) -> float:
    b = a.bars[t["date"]]
    c, q, signal = t["code"], t["quote"], t["signal"]
    if not signal <= q < t["date"] or t["quantity"] <= 0 or t["rule"] != prior["pool"][c]:
        raise ArithmeticError("日期、数量或规则异常")
    if (
        a.events[t["rule"]].get(signal) != t["action"]
        or b.get("no_open")
        or "split" in b
        or b["check_high"] == b["check_low"]
    ):
        raise ArithmeticError("无有效信号或不可成交")
    _same(b["check_open"], t["price"])
    gross = t["price"] * t["quantity"]
    fee = max(float(MINIMUM), gross * float(setup.fee))
    _same(fee, t["fee"])
    if t["action"] == BUY:
        _buy(t, a, setup, prior["sessions"], prior, prior["targets"])
        qty[c] = qty.get(c, 0) + t["quantity"]
        return -gross - fee
    if t["action"] != SELL or t["quantity"] != min(qty[c], a.features[q].capacity):
        raise ArithmeticError("卖单超量或未尽量退出")
    qty[c] -= t["quantity"]
    if not qty[c]:
        del qty[c]
    return gross - fee


def _orders(result: dict, index: dict[str, int], setup: Setup) -> dict[str, list[dict]]:
    by_day: dict[str, list[dict]] = defaultdict(list)
    for trade in [*result["trades"], *result["missed"]]:
        if index[trade["date"]] - index[trade["quote"]] != setup.lag:
            raise ArithmeticError("信号到成交时延异常")
        by_day[trade["date"]].append(trade)
    for rows in by_day.values():
        rows.sort(key=lambda x: x["sequence"])
    return by_day


def _miss(t: dict, a: Asset, prior: dict, setup: Setup, qty: dict) -> None:
    b = a.bars.get(t["date"])
    buy = t["action"] == BUY
    if (
        b
        and not b.get("no_open")
        and "split" not in b
        and b["check_high"] != b["check_low"]
        and (not buy or b["check_open"] <= t["limit"])
    ):
        raise ArithmeticError("漏记可成交的订单")
    if a.events[t["rule"]].get(t["signal"]) != t["action"]:
        raise ArithmeticError("撤单无信号")
    if buy:
        # 即使开盘跳空也应占用前夜预算，检查限价和数量后取消后续续单。
        _buy(dict(t, price=0, fee=0), a, setup, prior["sessions"], prior, prior["targets"])
        prior["targets"].pop(t["code"])
    elif t["quantity"] != min(qty[t["code"]], a.features[t["quote"]].capacity):
        raise ArithmeticError("撤销卖单数量不符")


def _check_day(row: dict, cash: float, qty: dict, marks: dict, coupons: dict, setup: Setup, nav: float) -> None:
    mv = sum(n * marks[c] for c, n in qty.items())
    value = cash + mv + sum(coupons.values())
    if row["units"] != qty or cash < -TOL or len(qty) > setup.slots:
        raise ArithmeticError("持仓或现金异常")
    for left, right in [
        (cash, row["cash"]),
        (sum(coupons.values()), row["receivable"]),
        (mv, value * row["exposure"]),
        (value, row["value"]),
        (value / setup.initial, nav),
    ]:
        _same(left, right)


def _transactions(
    orders: list[dict], assets: Assets, setup: Setup, prior: dict, qty: dict, index: dict[str, int], cash: float
) -> float:
    seen = set()
    for number, t in enumerate(orders):
        if t["sequence"] != number or t["code"] in seen:
            raise ArithmeticError("同一标的重复成交")
        seen.add(t["code"])
        prior["age"] = index[t["quote"]] - index[t["signal"]]
        if "price" not in t:
            _miss(t, assets[t["code"]], prior, setup, qty)
            continue
        change = _verify_trade(t, assets[t["code"]], setup, prior, qty)
        cash += change
        if prior["release"] and t["code"] == prior["release"][0] and t["action"] == SELL:
            prior["net"] += change
        _same(cash, t["cash"])
    return cash


def _calendar(result: dict) -> list[str]:
    dates = result["dates"]
    if not dates or dates != sorted(set(dates)):
        raise ArithmeticError("日历无效")
    if any(len(dates) != len(result[k]) for k in ("ledger", "nav", "sweep") if k in result):
        raise ArithmeticError("日账长度错位")
    return dates


def _settle(assets: Assets, d: str, qty: dict, coupons: dict, cash: float) -> float:
    for c, n in qty.items():
        b = assets[c].bars.get(d, {})
        qty[c] = ceil(n * b.get("split", 1) - 1e-9)
        if b.get("dps"):
            coupons[b["pay_date"]] += qty[c] * b["dps"]
    for pay in [p for p in coupons if p < d]:
        cash += coupons.pop(pay)
    return cash


def verify(
    result: dict,
    assets: Assets,
    pool: Pool,
    setup: Setup,
    sessions: int,
    *,
    economical: bool = False,
    guarded: bool = False,
    release: tuple[str, tuple[str, ...]] | None = None,
    gap: Decimal = GAP,
) -> int:
    dates = _calendar(result)
    index = {d: i for i, d in enumerate(dates)}
    by_day = _orders(result, index, setup)
    cash = float(setup.initial)
    credits: list[tuple] = []
    balances: dict = {}
    qty: dict = {}
    marks: dict = {}
    coupons: dict[str, float] = defaultdict(float)
    for i, d in enumerate(dates):
        prior: dict = {
            "release": release,
            "credits": credits,
            "net": 0.0,
            "old": set(qty),
            "gap": float(gap),
            "free": cash - (result["sweep"][i - 1]["principal"] if guarded and i else 0),
            "value": result["ledger"][i - 1]["value"] if i else cash,
            "pool": pool,
            "economical": economical,
            "sessions": sessions,
            "targets": balances,
        }
        cash = _settle(assets, d, qty, coupons, cash)
        cash = _transactions(by_day[d], assets, setup, prior, qty, index, cash)
        if "sweep" in result:
            row = result["sweep"][i]
            cash += row["paid"] - row["fee"]
            if cash + TOL < row["principal"]:
                raise ArithmeticError("回购超出现金")
        for c in qty:
            if d in assets[c].bars:
                marks[c] = assets[c].bars[d]["check_close"]
        _check_day(result["ledger"][i], cash, qty, marks, coupons, setup, result["nav"][i])
    if release:
        _audit_credits(result["releases"], credits)
    return len(dates)
