from __future__ import annotations

import math
from dataclasses import dataclass

from grid import config


@dataclass(frozen=True)
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    prev_close: float | None = None
    adj_factor: float = 1.0


@dataclass(frozen=True)
class Fees:
    """交易成本(比率均为小数): 佣金/滑点/印花税, 佣金含每笔最低值。"""

    commission: float = config.COMMISSION_BP / 10000
    min_commission: float = config.MIN_COMMISSION
    slippage: float = config.SLIPPAGE_BP / 10000
    stamp_tax: float = config.STAMP_TAX_STOCK_BP / 10000

    @classmethod
    def for_kind(
        cls,
        kind: str,
        commission_bp: float | None = None,
        slippage_bp: float | None = None,
        stamp_bp: float | None = None,
        min_commission: float | None = None,
    ) -> Fees:
        return cls(
            commission=(config.COMMISSION_BP if commission_bp is None else commission_bp) / 10000,
            min_commission=config.MIN_COMMISSION if min_commission is None else min_commission,
            slippage=(config.SLIPPAGE_BP if slippage_bp is None else slippage_bp) / 10000,
            stamp_tax=(config.STAMP_TAX_ETF_BP if kind == "etf" else config.STAMP_TAX_STOCK_BP) / 10000
            if stamp_bp is None
            else stamp_bp / 10000,
        )


def _decimals(tick: float) -> int:
    return 3 if tick < 0.01 else 2


def quantize(x: float, tick: float) -> float:
    """对齐最小报价单位(四舍五入, 用于价格本身)。"""
    nd = _decimals(tick)
    step = round(x / tick)
    return round(step * tick, nd)


def floor_tick(x: float, tick: float) -> float:
    """向下取整到 tick: N 格总宽不超过参考波幅(验收样例 15.18/4=3.795 → 3.79)。"""
    nd = _decimals(tick)
    step = math.floor(x / tick + config.EPS)
    return round(step * tick, nd)


def pct_linear(sorted_vals: list[float], p: float) -> float:
    """分位数(线性插值, 与 numpy.percentile 默认口径一致)。"""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    k = (n - 1) * p
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] * (hi - k) + sorted_vals[hi] * (k - lo)


# ---------------------------------------------------------------- 成本核算


def buy_cash(px: float, qty: int, fees: Fees) -> float:
    """买入总现金支出(含滑点与佣金)。"""
    amount = px * (1 + fees.slippage) * qty
    return amount + max(amount * fees.commission, fees.min_commission)


def sell_cash(px: float, qty: int, fees: Fees) -> float:
    """卖出净回款(含滑点、佣金、印花税)。"""
    amount = px * (1 - fees.slippage) * qty
    return amount - max(amount * fees.commission, fees.min_commission) - amount * fees.stamp_tax


# ---------------------------------------------------------------- 定价


def atr_pct(bars: list[Bar]) -> float:
    """定价窗内平均真实波幅占收盘比例(衡量"一天平均抖多少", 用作格距标尺)。"""
    vals = []
    for i, b in enumerate(bars):
        prev = bars[i - 1].close if i else b.close
        tr = max(b.high - b.low, abs(b.high - prev), abs(b.low - prev))
        if b.close > 0:
            vals.append(tr / b.close)
    return sum(vals) / len(vals) if vals else 0.0


def price_grid(bars: list[Bar], n_grid: int, width_coef: float, tick: float) -> dict:
    """分位定价: L/H 量宽度, 末收盘 A 定中心, 等距画 N+1 条线。"""
    lows = sorted(b.low for b in bars)
    highs = sorted(b.high for b in bars)
    low_ref = pct_linear(lows, config.PCT_LOW)
    high_ref = pct_linear(highs, config.PCT_HIGH)
    anchor = bars[-1].close
    amp = high_ref - low_ref
    nd = _decimals(tick)
    d = floor_tick(amp * width_coef / n_grid, tick) if amp > 0 else 0.0
    lines = [round(anchor + (k - n_grid // 2) * d, nd) for k in range(n_grid + 1)]
    atr = atr_pct(bars)
    return {
        "n_grid": n_grid,
        "width_coef": width_coef,
        "low_ref": round(low_ref, 4),
        "high_ref": round(high_ref, 4),
        "amplitude": round(amp, 4),
        "anchor": round(anchor, nd),
        "d": d,
        "d_raw": round(amp * width_coef / n_grid, 6),
        "atr_pct": round(atr, 6),
        "d_atr": round(d / (atr * anchor), 3) if atr > 0 and anchor > 0 else None,
        "lines": lines,
        "first": bars[0].date,
        "last": bars[-1].date,
        "days": len(bars),
    }


def line_rows(grid: dict) -> list[dict]:
    n = grid["n_grid"]
    out = []
    for i, px in enumerate(grid["lines"]):
        if i < n // 2:
            kind = "buy"
        elif i == n // 2:
            kind = "center"
        else:
            kind = "sell"
        out.append({"index": i, "price": px, "kind": kind})
    return out


# ---------------------------------------------------------------- 仓位


def weakest_round_net(grid: dict, qty: int, fees: Fees) -> float:
    """最弱相邻档往返的扣费净利率(买 i 档 → 卖 i+1 档)。"""
    lines = grid["lines"]
    worst = None
    for i in range(len(lines) - 1):
        cost = buy_cash(lines[i], qty, fees)
        if cost <= 0:
            continue
        net = (sell_cash(lines[i + 1], qty, fees) - cost) / cost
        worst = net if worst is None else min(worst, net)
    return 0.0 if worst is None else worst


def size_position(grid: dict, capital: float, fees: Fees) -> dict:
    """整手配置: 取同时满足 预留5%/压力≤12%/最弱往返≥0.25% 的最大手数。"""
    n = grid["n_grid"]
    lines = grid["lines"]
    center = lines[n // 2]
    lowers = lines[: n // 2]
    per_round = sum(lowers) + center * (n // 2)
    if per_round <= 0:
        return {"qty": 0, "ok": False, "reason": "档价异常, 无法配置仓位"}

    max_lots = int(capital // (per_round * config.LOT)) + 1
    for qty in range(min(max_lots, 2000) * config.LOT, 0, -config.LOT):
        base_shares = qty * (n // 2)
        base_cost = buy_cash(center, base_shares, fees)
        buy_cost = sum(buy_cash(p, qty, fees) for p in lowers)
        total = base_cost + buy_cost
        cash_left = capital - total
        if cash_left < capital * config.SIZE_RESERVE_RATIO:
            continue
        shares_full = qty * n
        # 压力情景: 买满后跌穿网格下沿(lowest line)再跌 5% 并清仓 —— 不是止损, 只量风险
        stress_px = lines[0] * (1 - config.SIZE_STRESS_DROP)
        stress_liq = sell_cash(stress_px, shares_full, fees)
        stress_loss = total - stress_liq
        if stress_loss > capital * config.SIZE_STRESS_LOSS_MAX:
            continue
        weakest = weakest_round_net(grid, qty, fees)
        if weakest < config.SIZE_MIN_ROUND_NET:
            continue
        # 报告口径: 以全部买满(底仓+全部下档)为成本, 现金为 0 时的静态快照
        return {
            "ok": True,
            "qty": qty,
            "base_shares": base_shares,
            "base_cost": round(base_cost, 2),
            "lowers_cost": round(buy_cost, 2),
            "total_cost": round(total, 2),
            "cash_left": round(cash_left, 2),
            "reserve_ratio": round(cash_left / capital, 6),
            "stress_price": round(stress_px, 4),
            "stress_liq": round(stress_liq, 2),
            "stress_loss": round(stress_loss, 2),
            "stress_loss_pct": round(stress_loss / capital, 6),
            "weakest_round_net": round(weakest, 6),
            "shares_full": shares_full,
        }
    return {"ok": False, "qty": 0, "reason": "一手也不满足资金/成本/风险约束(缩小本金或加宽波幅)"}


# ---------------------------------------------------------------- 断点与跳空
