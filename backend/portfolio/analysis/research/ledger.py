"""独立分账户回放。信号与执行分离，未到账股息计权益但不可交易。

2026-07-21 科创芯片三倍折算，不能用原始价比直接计算持仓跌幅。
先结算原持有人的权益，再按开盘价交易，每日用损益恒等式核验现金和持仓。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal

from portfolio.analysis.research.prices import audit_window

ZERO = Decimal(0)
ONE = Decimal(1)
TOL = Decimal("1e-12")  # 仅容忍十进制除法尾差


@dataclass(frozen=True)
class Terms:
    """假设每只基金初始十万元。费率含估算滑点，可切换为更高成本。"""

    capital: Decimal = Decimal(100000)
    fee: Decimal = Decimal("0.0005")
    minimum: Decimal = Decimal(5)
    lot: int = 100
    delay: int = 1

    def __post_init__(self) -> None:
        if self.delay < 1 or self.lot < 1 or self.capital <= 0 or self.minimum < 0 or not ZERO <= self.fee < ONE:
            raise ValueError("无效的回放配置")


@dataclass
class Account:
    cash: Decimal
    units: Decimal = ZERO
    dividends: dict[str, Decimal] = field(default_factory=dict)
    fills: list[dict] = field(default_factory=list)

    def equity(self, close: Decimal) -> Decimal:
        return self.cash + self.units * close + sum(self.dividends.values(), ZERO)

    def settle(self, bar: dict) -> tuple[Decimal, Decimal]:
        """先处理昨收持仓，分红到账日假设收盘才可用，下一交易日起允许复用。"""
        self.units *= Decimal(str(bar.get("split", 1)))
        if self.units != self.units.to_integral_value():
            raise ValueError("存在零碎折算份额，需按对应公告确认取整规则")
        dividend = self.units * Decimal(str(bar.get("dps", 0)))
        if dividend:
            pay = bar["pay_date"]
            self.dividends[pay] = self.dividends.get(pay, ZERO) + dividend
        due = [day for day in self.dividends if day < bar["date"]]
        paid = sum((self.dividends.pop(day) for day in due), ZERO)
        self.cash += paid
        return dividend, paid

    def fill(self, bar: dict, order: dict, terms: Terms) -> tuple[Decimal, Decimal]:
        """费用进入购买力约束，卖出时清空全部持仓，包括折算后的余股。"""
        buy = order["action"] == "BUY"
        if buy and self.units:
            raise ValueError("重复建仓")
        if bar["high"] == bar["low"] and (buy or self.units):
            raise ValueError(f"{bar['date']} 一字行情需单独核实成交可行性")
        price = Decimal(str(bar["open"]))
        weight = Decimal(str(order.get("weight", 1)))
        if not weight.is_finite() or not ZERO < weight <= ONE:
            raise ValueError("仓位上限必须在 (0,1] 内")
        budget = self.cash * weight
        available = min(budget - terms.minimum, budget / (ONE + terms.fee))
        size = (available / (price * terms.lot)).to_integral_value(rounding=ROUND_FLOOR)
        delta = size * terms.lot if buy else -self.units
        if buy and delta <= 0:
            raise ValueError("可用现金不足一手")
        if not delta:
            return ZERO, ZERO  # 窗口前建仓的首笔卖单不执行
        amount = delta * price
        cost = max(abs(amount) * terms.fee, terms.minimum)
        self.cash -= amount + cost
        self.units += delta
        self.fills.append(
            {
                "signal": order["date"],
                "date": bar["date"],
                "action": order["action"],
                "price": float(price),
                "quantity": int(abs(delta)),
                "weight": float(weight) if buy else 0.0,
                "cost": float(cost),
                "cash": float(self.cash),
                "reason": order.get("reason", ""),
            }
        )
        return delta, cost


def _orders(signals: list[dict], dates: list[str], delay: int) -> dict[str, dict]:
    """仅将窗口内的信号排到未来日历槽位，不接受未知日期、重复方向和乱序。"""
    index = {d: i for i, d in enumerate(dates)}
    orders = {}
    previous = ""
    action = ""
    for s in signals:
        d = s["date"]
        if d <= previous or s["action"] not in ("BUY", "SELL") or s["action"] == action:
            raise ValueError(f"{d} 信号乱序、重复或方向错误")
        previous, action = d, s["action"]
        if not dates[0] <= d <= dates[-1]:
            continue
        if d not in index:
            raise ValueError(f"{d} 信号不在交易日历内")
        i = index[d] + delay
        if i < len(dates):
            orders[dates[i]] = s
    return orders


def replay(bars: list[dict], signals: list[dict], dates: list[str], terms: Terms, passive: bool = False) -> dict:
    """使用完整原始行情。输入交易日历必须覆盖回测区间，末日未成交信号不结算。"""
    audit_window(bars, dates)
    orders = _orders(signals, dates, terms.delay)
    if passive:
        orders = {dates[0]: {"date": None, "action": "BUY", "reason": "期初买入持有"}}
    book = Account(terms.capital)
    nav, exposure = {}, {}
    previous = terms.capital
    marked = ZERO
    for bar in bars:
        day = bar["date"]
        if not dates[0] <= day <= dates[-1]:
            continue
        op, close = Decimal(str(bar["open"])), Decimal(str(bar["close"]))
        dividend, _ = book.settle(bar)
        holding_pnl = book.units * close - marked + dividend
        delta, cost = book.fill(bar, orders[day], terms) if day in orders else (ZERO, ZERO)
        equity = book.equity(close)
        pnl = holding_pnl + delta * (close - op) - cost
        if book.cash < -TOL or book.units < 0 or equity <= 0 or abs(equity - previous - pnl) > TOL:
            raise ArithmeticError(f"{day} 资金不平或负仓位")
        previous, marked = equity, book.units * close
        nav[day] = float(equity / terms.capital)
        exposure[day] = float(marked / equity)
    return {
        "nav": nav,
        "exposure": exposure,
        "fills": book.fills,
        "units": int(book.units),
        "receivable": float(sum(book.dividends.values(), ZERO)),
    }
