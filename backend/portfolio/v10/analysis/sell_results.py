"""按批次和实际成交份数归集已卖出的成本、费用与除息权益。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from portfolio.analysis.focus.book import ONE, ZERO
from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.refine import BUY, SELL

TradeKey = tuple[str, str, int]
SellResult = dict[str, float]
PERCENT = 100


def trade_key(t: dict) -> TradeKey:
    return t["date"], t["code"], t["sequence"]


@dataclass
class Basis:
    units: int = 0
    cost: Decimal = ZERO
    dividend: Decimal = ZERO

    def settle(self, bar: dict) -> None:
        # 与现金账一致，先调整隔夜持仓份数，除息权益归隔夜持仓。
        adjusted = self.units * Decimal(str(bar.get("split", ONE)))
        if adjusted != int(adjusted) and bar.get("rounding") != "ceil":
            raise ValueError("折算无取整规则")
        self.units = int(adjusted.to_integral_value(rounding=ROUND_CEILING))
        self.dividend += self.units * Decimal(str(bar.get("dps") or ZERO))

    def sell(self, units: int, proceeds: Decimal) -> SellResult:
        if not 0 < units <= self.units or self.cost <= ZERO:
            raise ArithmeticError("卖出成交无法匹配持仓成本")
        if units == self.units:
            cost, dividend = self.cost, self.dividend
        else:
            cost = self.cost * units / self.units
            dividend = self.dividend * units / self.units
        self.cost -= cost
        self.dividend -= dividend
        self.units -= units
        profit = proceeds - cost + dividend
        return {
            "cost": float(cost),
            "net_proceeds": float(proceeds),
            "dividend": float(dividend),
            "profit": float(profit),
            "return_pct": float(profit / cost * PERCENT),
        }


def realized_sales(book: dict, assets: Assets) -> dict[TradeKey, SellResult]:
    """移动加权平均成本。未成交委托不进入此计算，分红在除息日计入。"""
    daily: dict[str, list[dict]] = defaultdict(list)
    for t in book["trades"]:
        daily[t["date"]].append(t)
    held: dict[str, Basis] = {}
    results: dict[TradeKey, SellResult] = {}
    for day, row in zip(book["dates"], book["ledger"]):
        for code, basis in held.items():
            basis.settle(assets[code].bars.get(day, {}))
        for t in sorted(daily.get(day, []), key=lambda t: t["sequence"]):
            code, units = t["code"], t["quantity"]
            gross = units * Decimal(str(t["price"]))
            fee = Decimal(str(t["fee"]))
            if t["action"] == BUY:
                basis = held.setdefault(code, Basis())
                basis.units += units
                basis.cost += gross + fee
            elif t["action"] == SELL:
                basis = held[code]
                results[trade_key(t)] = basis.sell(units, gross - fee)
                if basis.units == 0:
                    del held[code]
        if {code: basis.units for code, basis in held.items()} != row["units"]:
            raise ArithmeticError(f"{day} 卖出成本与账本持仓无法核平")
    return results
