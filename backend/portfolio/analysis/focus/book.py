"""共用现金账本。买单前收盘预定份数，不得用次日开盘价倒算或复用同批卖款。

2021-05-28 消费 ETF 停牌，2022-09-02 中证1000停牌。停牌仅延用最近估值。
合并、折算按公告向上取整。只在次日开盘模拟成交，高开超过预算保护价放弃。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from portfolio.analysis.focus.profiles import LOT, PROFILE, Asset

ZERO = Decimal(0)
ONE = Decimal(1)
MINIMUM = Decimal(5)
GAP = Decimal("1.05")  # 用前收上浮 5% 保守预留，超过该报价则不买
TICK = Decimal("0.001")


@dataclass(frozen=True)
class Setup:
    slots: int = 3
    initial: int = 1_700_000
    fee: Decimal = Decimal("0.0005")
    lag: int = 1  # 从信号收盘到开盘成交间隔
    capital_fraction: Decimal = ONE  # 分给全部槽位的资金上限，市值变化后不强制再平衡

    def __post_init__(self) -> None:
        if not ZERO < self.capital_fraction <= ONE:
            raise ValueError("无效资金分配")
        if self.slots < 1 or self.lag < 1 or self.initial <= 0 or not ZERO <= self.fee < ONE:
            raise ValueError("无效组合配置")


@dataclass(frozen=True)
class Order:
    code: str
    rule: str
    signal: str
    action: str
    units: int
    limit: Decimal = ZERO


@dataclass
class Holding:
    rule: str
    units: int
    close: Decimal
    sell_signal: str = ""


@dataclass
class Book:
    cash: Decimal
    holdings: dict[str, Holding] = field(default_factory=dict)
    dividends: dict[str, Decimal] = field(default_factory=dict)
    trades: list[dict] = field(default_factory=list)
    missed: list[dict] = field(default_factory=list)

    def value(self) -> Decimal:
        return self.cash + sum(self.dividends.values(), ZERO) + sum(h.units * h.close for h in self.holdings.values())

    def settle(self, assets: dict[str, Asset], day: str) -> None:
        for date in [d for d in self.dividends if d < day]:
            self.cash += self.dividends.pop(date)
        for c, h in self.holdings.items():
            bar = assets[c].bars.get(day)
            if not bar:
                continue
            qty = h.units * Decimal(str(bar.get("split", 1)))
            if int(qty) != qty and bar.get("rounding") != "ceil":
                raise ValueError(f"{c} 折算无取整规则")
            h.units = int(qty.to_integral_value(rounding=ROUND_CEILING))
            if bar.get("dps"):
                pay = bar["pay_date"]
                self.dividends[pay] = self.dividends.get(pay, ZERO) + h.units * Decimal(str(bar["dps"]))

    def fill(self, order: Order, bar: dict | None, day: str, setup: Setup) -> None:
        buy = order.action == "BUY"
        code = order.code
        if order.action not in ("BUY", "SELL") or buy == (code in self.holdings) or order.signal >= day:
            raise ArithmeticError("买卖方向、日期或原持仓矛盾")
        if bar is None or bar["high"] == bar["low"] or (buy and ("split" in bar or bar["open"] > float(order.limit))):
            self.missed.append({"date": day, "code": code, "signal": order.signal, "action": order.action})
            return
        px = Decimal(str(bar["open"]))
        qty = order.units if buy else self.holdings[code].units
        if qty <= 0 or (buy and qty % LOT):
            raise ArithmeticError("无效成交数量")
        gross = qty * px
        fee = max(gross * setup.fee, MINIMUM)
        self.cash += (-gross if buy else gross) - fee
        if buy:
            self.holdings[code] = Holding(order.rule, qty, px)
        else:
            del self.holdings[code]
        self.trades.append(
            {
                "date": day,
                "signal": order.signal,
                "code": code,
                "action": order.action,
                "rule": order.rule,
                "quantity": qty,
                "price": float(px),
                "fee": float(fee),
                "cash": float(self.cash),
            }
        )
        groups = {PROFILE[c][1] for c in self.holdings}
        if self.cash < ZERO or len(groups) != len(self.holdings) or len(groups) > setup.slots:
            raise ArithmeticError("现金、风险组或最大持仓数违规")


def reserve(asset: Asset, rule: str, day: str, amount: Decimal, setup: Setup) -> tuple[Order | None, Decimal]:
    """限价及费用均占用预算，不能把同一笔现金预订给不同标的。"""
    limit = (Decimal(str(asset.bars[day]["close"])) * GAP).quantize(TICK, rounding=ROUND_FLOOR)
    available = min(amount - MINIMUM, amount / (ONE + setup.fee))
    units = min(int(available // (limit * LOT)) * LOT, asset.features[day].capacity)
    if units <= 0:
        return None, ZERO
    gross = units * limit
    return Order(asset.code, rule, day, "BUY", units, limit), gross + max(gross * setup.fee, MINIMUM)
