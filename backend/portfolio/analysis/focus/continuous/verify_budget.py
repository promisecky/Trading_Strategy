"""用浮点数独立复算可买整手数和同日实收卖款可补足的后续额度。"""

from __future__ import annotations

from math import floor, isclose

from portfolio.analysis.focus.audit import TOL
from portfolio.analysis.focus.book import MINIMUM, Setup
from portfolio.analysis.focus.profiles import LOT, Asset


def _quantity(amount: float, limit: float, setup: Setup) -> int:
    n = floor((amount + TOL) / limit / LOT) * LOT
    while n > 0 and limit * n + max(float(MINIMUM), n * limit * float(setup.fee)) > amount + TOL:
        n -= LOT
    return max(0, n)


def _restore(t: dict, a: Asset, ticket: dict, prior: dict, setup: Setup) -> None:
    """独立重算实收卖款可修复的预算。当天的 free 不增加。"""
    rule = prior["release"]
    if not rule or t["code"] not in rule[1] or t["signal"] != t["quote"] or not t["price"]:
        return
    cap = prior["value"] * a.features[t["signal"]].weight * float(setup.capital_fraction) / setup.slots
    credit = min(prior["net"], cap - ticket["cash"])
    if credit <= 0:
        return
    qty = _quantity(ticket["cash"] + credit, t["limit"], setup)
    if qty <= ticket["remaining"]:
        return
    prior["net"] -= credit
    prior["credits"].append(
        (t["code"], t["signal"], t["date"], credit, qty - ticket["remaining"], t["limit"], ticket["remaining"])
    )
    ticket.update(cash=ticket["cash"] + credit, remaining=qty)


def _audit_credits(log: list[dict], credits: list[tuple]) -> None:
    if len(log) != len(credits):
        raise ArithmeticError("预算修复笔数不符")
    for row, (c, d, day, amount, extra, limit, first) in zip(log, credits):
        if (row["code"], row["signal"], row["settled"], row["added"], row["first"]) != (c, d, day, extra, first):
            raise ArithmeticError("预算修复凭据异常")
        if not all(isclose(x, row[k], rel_tol=0, abs_tol=TOL) for x, k in [(amount, "credit"), (limit, "limit")]):
            raise ArithmeticError("恢复额度或保护价不符")
