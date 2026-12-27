"""2025-04-07 国债占用小盘预算。首笔成交后以实收净款补足原上限，绝不回填同场交易。"""

from __future__ import annotations

from decimal import Decimal

from portfolio.analysis.focus.book import ZERO
from portfolio.analysis.focus.continuous.execution import State, Target, Ticket, _afford
from portfolio.analysis.focus.domestic.history import BOND
from portfolio.analysis.focus.refine import BUY, SELL
from portfolio.v10.analysis.leader import PAIR, Leader


def extend_budget(
    state: State, r: Leader, orders: list[Ticket], fills: list[dict], prior: Decimal, index: int, log: list[dict]
) -> None:
    """只扩充下一次排单的可用目标。保留原限价、有效期和佣金约束。"""
    net = sum(
        (
            Decimal(str(t["price"])) * t["quantity"] - Decimal(str(t["fee"]))
            for t in fills
            if t["code"] == BOND and t["action"] == SELL
        ),
        ZERO,
    )
    if net <= ZERO:
        return
    buys = {(t["code"], t["signal"]): t for t in fills if t["action"] == BUY}
    for order in orders:
        c, d = order.code, order.origin
        fill = buys.get((c, d))
        if c not in PAIR or order.quote != d or not fill:
            continue
        first = next(t for t in reversed(state.attempts) if t["code"] == c and t["signal"] == d)
        budget = Decimal(str(first["budget"]))
        cap = prior * Decimal(str(r.assets[c].features[d].weight)) * state.setup.capital_fraction / state.setup.slots
        credit = min(net, cap - budget)
        if credit <= ZERO:
            continue
        goal = _afford(budget + credit, order.limit, state.setup.fee)
        if goal <= first["target"]:
            continue
        paid = Decimal(str(fill["price"])) * fill["quantity"] + Decimal(str(fill["fee"]))
        expiry = index - state.setup.lag + state.sessions - 1
        state.active[c] = Target(d, order.limit, goal - fill["quantity"], budget + credit - paid, expiry)
        log.append(
            {
                "code": c,
                "signal": d,
                "settled": fill["date"],
                "credit": float(credit),
                "added": goal - first["target"],
                "limit": float(order.limit),
                "first": first["target"],
            }
        )
        net -= credit
