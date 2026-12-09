"""网格引擎(纯计算, 无 I/O): 分位定价 → 整手仓位 → 稳健筛选 → 逐日回放。

设计原则(与需求文本一一对应):
  - 人不参与"线怎么画", 程序不参与"哪段行情值得参考": 定价区间与回放开始日由用户给定,
    回放期数据绝不回流到参数选择;
  - 稳健筛选的每一段都只使用"该段开始前"的数据重估线与仓位, 段内冻结;
  - 回放严格执行 T+1、单日最多一档、严格穿线、开盘越线按开盘价、越界不加档不强平。

术语:
  L/H       参考下沿/上沿(10/90 分位, 线性插值)
  A         锚价 = 定价区间末收盘
  d         格距(已对齐最小报价单位, 向下取整)
  lines     N+1 条冻结档价, lines[N/2] = A
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import median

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
    def for_kind(cls, kind: str, commission_bp: float | None = None,
                 slippage_bp: float | None = None, stamp_bp: float | None = None,
                 min_commission: float | None = None) -> Fees:
        return cls(
            commission=(config.COMMISSION_BP if commission_bp is None else commission_bp) / 10000,
            min_commission=config.MIN_COMMISSION if min_commission is None else min_commission,
            slippage=(config.SLIPPAGE_BP if slippage_bp is None else slippage_bp) / 10000,
            stamp_tax=(
                config.STAMP_TAX_ETF_BP if kind == "etf" else config.STAMP_TAX_STOCK_BP
            ) / 10000 if stamp_bp is None else stamp_bp / 10000,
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

def analyze_breaks(bars: list[Bar], kind: str) -> dict:
    """跳空核实 + 前收基准变化检出。

    大跳空(股票≥8%/ETF≥5%)且前收与上一交易日收盘一致 → 真实波动, 保留;
    前收无法核实 → 拦截; 前收基准变化(除权/送转)≥0.5% → 记事件并在定价时折算。
    """
    gap_thr = config.GAP_ETF if kind == "etf" else config.GAP_STOCK
    events: list[dict] = []
    blocks: list[dict] = []
    real_gaps: list[dict] = []
    minors: list[dict] = []
    for i, b in enumerate(bars):
        if b.adj_factor and abs(b.adj_factor - 1.0) >= config.ADJ_EVENT_TOL:
            events.append({"date": b.date, "factor": round(b.adj_factor, 6),
                           "note": "前收基准变化(除权/送转)"})
        elif b.adj_factor and abs(b.adj_factor - 1.0) > 0:
            minors.append({"date": b.date, "factor": round(b.adj_factor, 6)})
        if i == 0:
            continue
        prev_close = b.prev_close if b.prev_close is not None else None
        ref = prev_close if prev_close is not None else bars[i - 1].close
        if ref <= 0:
            continue
        gap = b.open / ref - 1.0
        if abs(gap) < gap_thr:
            continue
        if prev_close is None:
            blocks.append({"date": b.date, "gap": round(gap, 6), "reason": "前收无法核实"})
        else:
            real_gaps.append({"date": b.date, "gap": round(gap, 6), "kept": True})
    return {"events": events, "blocks": blocks, "real_gaps": real_gaps, "minors": minors}


def adjust_bars(bars: list[Bar], events: list[dict], tick: float) -> list[Bar]:
    """把事件前价格乘以 新前收÷上一收盘(多次连乘), 统一到终点口径。"""
    if not events:
        return bars
    ev = sorted(events, key=lambda e: e["date"])
    nd = _decimals(tick)
    out: list[Bar] = []
    for b in bars:
        f = 1.0
        for e in ev:
            if b.date < e["date"]:
                f *= e["factor"]
        if f == 1.0:
            out.append(b)
            continue
        out.append(
            Bar(
                date=b.date,
                open=round(b.open * f, nd),
                high=round(b.high * f, nd),
                low=round(b.low * f, nd),
                close=round(b.close * f, nd),
                prev_close=None if b.prev_close is None else round(b.prev_close * f, nd),
                adj_factor=b.adj_factor,
            )
        )
    return out


# ---------------------------------------------------------------- 趋势排除

def trend_check(bars: list[Bar], grid: dict) -> dict:
    """稳健估线的趋势排除: 首尾中位数差 / 末收盘越界。"""
    closes = [b.close for b in bars]
    n_tail = max(1, int(len(closes) * config.TREND_TAIL_RATIO))
    head = median(closes[:n_tail])
    tail = median(closes[-n_tail:])
    amp = grid["amplitude"]
    diff = abs(tail - head)
    median_ratio = diff / amp if amp > 0 else 9.9
    end = closes[-1]
    out_high = end - grid["high_ref"]
    out_low = grid["low_ref"] - end
    out = max(out_high, out_low, 0.0)
    out_ratio = out / amp if amp > 0 else 9.9
    ok = median_ratio <= config.TREND_MEDIAN_DIFF_RATIO and out_ratio <= config.TREND_END_OUT_RATIO
    reason = ""
    if median_ratio > config.TREND_MEDIAN_DIFF_RATIO:
        reason = f"首尾 20% 收盘中位数差 {diff:.2f} 超过波幅 72%({amp * 0.72:.2f}), 明显趋势"
    elif out_ratio > config.TREND_END_OUT_RATIO:
        reason = f"末收盘 {end:.2f} 超出 [{grid['low_ref']:.2f},{grid['high_ref']:.2f}] 达波幅 25% 以上"
    return {
        "ok": ok,
        "reason": reason,
        "median_diff": round(diff, 4),
        "median_ratio": round(median_ratio, 4),
        "end_out_ratio": round(out_ratio, 4),
        "head": round(head, 4),
        "tail": round(tail, 4),
    }


# ---------------------------------------------------------------- 回放

def attach_pnl(trades: list[dict]) -> list[list[float]]:
    """按**后进先出**配对卖出与买入, 给每笔卖出写入该笔实现盈亏(含双边费用)。

    网格的语义是"在下一档卖回刚买的那一格", 所以用 LIFO 而不是 FIFO:
    36.82 买一格、40.61 卖一格 —— 这笔卖出的盈亏就该对盖 36.82 那笔成本。
    买入笔无实现盈亏(pnl=None)。返回剩余持仓批次 [[股数, 成本], ...]。
    """
    lots: list[list[float]] = []  # [剩余股数, 剩余成本]
    for t in trades:
        flow = float(t.get("cash_flow") or 0.0)
        if t["action"] == "BUY":
            lots.append([float(t["shares"]), -flow])
            t["pnl"] = None
            t["pnl_pct"] = None
            continue
        remain = float(t["shares"])
        cost = 0.0
        while remain > config.EPS and lots:
            lot = lots[-1]
            take = min(remain, lot[0])
            part = lot[1] * take / lot[0] if lot[0] > 0 else 0.0
            lot[0] -= take
            lot[1] -= part
            cost += part
            remain -= take
            if lot[0] <= config.EPS:
                lots.pop()
        pnl = flow - cost
        t["pnl"] = round(pnl, 2)
        t["pnl_pct"] = round(pnl / cost, 6) if cost > 0 else None
    return lots

def replay(bars: list[Bar], grid: dict, qty: int, capital: float, fees: Fees,
           trading_days: list[str] | None = None, entry_gate: bool = True,
           gap_thr: float = config.GAP_STOCK, stop_mode: str = "none",
           stop_pct: float = 0.0, keep_lots: int = 0) -> dict:
    """逐日回放: 首个可成交开盘建底仓 → 每天只看上次成交档相邻两档 → 最多成交一 档。

    bars 为回放区间内的可成交日(升序); trading_days 为同区间交易日历(用于可交易 日占比)。
    stop_mode: none=不止损(原设计, 越界不强平) / line=收盘跌破最下档线×(1−stop_pct)
    / capital=浮亏达本金 stop_pct 即清仓; 触发后清仓离场并在当日收盘结束回放。
    keep_lots: 最少保留的档数(>0 时卖到该档位就不再卖, 避免趋势行情里被清光而完全踏空)。
    """
    n = grid["n_grid"]
    lines = grid["lines"]
    d = grid["d"]
    center_idx = n // 2
    if qty <= 0 or d <= 0:
        return {"ok": False, "reason": "仓位或格距为 0, 无法回放", "trades": [], "equity": []}
    if not bars:
        return {"ok": False, "reason": "回放区间内没有可交易日", "trades": [], "equity": []}

    anchor = lines[center_idx]
    cash = capital
    shares = 0
    level = center_idx
    trades: list[dict] = []
    equity: list[dict] = []
    ambiguous = 0
    failures: list[str] = []
    entry_px: float | None = None
    base_shares = qty * center_idx
    stopped: str | None = None
    stop_triggered = False

    for i, b in enumerate(bars):
        if (b.prev_close is None and i > 0
                and bars[i - 1].close > 0
                and abs(b.open / bars[i - 1].close - 1.0) >= gap_thr):
            stopped = f"{b.date} 前收无法核实且出现大跳空, 回放停止"
            break
        if b.adj_factor and abs(b.adj_factor - 1.0) >= config.ADJ_EVENT_TOL:
            stopped = f"{b.date} 出现价格基准变化(除权/送转), 回放停止"
            break

        if entry_px is None:
            # 首个可成交开盘: 锚价上下一个格距内且资金够用, 否则不追价
            if entry_gate and abs(b.open - anchor) > config.REPLAY_ENTRY_GRID_TOL * d:
                return {
                    "ok": False,
                    "reason": f"{b.date} 开盘 {b.open:.2f} 偏离锚价 {anchor:.2f} 超过一格距 {d:.2f}, 不追价",
                    "trades": [], "equity": [], "ambiguous": 0, "failures": [],
                }
            need = buy_cash(b.open, base_shares, fees)
            if need > cash + config.EPS:
                return {
                    "ok": False,
                    "reason": f"{b.date} 建底仓需 {need:.0f} 元, 超过本金 {cash:.0f} 元",
                    "trades": [], "equity": [], "ambiguous": 0, "failures": [],
                }
            cash -= need
            shares += base_shares
            entry_px = b.open
            trades.append({
                "date": b.date, "action": "BUY", "kind": "base", "price": round(b.open, 4),
                "shares": base_shares, "level": center_idx,
                "note": f"建底仓 {base_shares} 股 @ {b.open:.2f}(锚线 {anchor:.2f})",
                "cash": round(cash, 2), "shares_after": shares, "cash_flow": round(-need, 2),
            })
            equity.append({"date": b.date, "equity": round(cash + shares * b.close, 2), "close": b.close})
            continue  # 建仓当日不再交易

        buy_line = lines[level - 1] if level - 1 >= 0 else None
        sell_line = lines[level + 1] if level + 1 < len(lines) else None
        one_word = b.high <= b.low + config.EPS  # 一字板/无振幅: 不成交
        buy_hit = (not one_word) and buy_line is not None and b.low < buy_line - config.EPS
        sell_hit = (not one_word) and sell_line is not None and b.high > sell_line + config.EPS

        if buy_hit and sell_hit:
            ambiguous += 1  # 同日上下都穿且先后不明 → 跳过
        elif buy_hit and buy_line is not None:
            px = min(buy_line, b.open)
            need = buy_cash(px, qty, fees)
            if need > cash + config.EPS:
                failures.append(f"{b.date} 资金不足(需 {need:.0f}, 余 {cash:.0f})")
                stopped = failures[-1]
            else:
                cash -= need
                shares += qty
                level -= 1
                trades.append({
                    "date": b.date, "action": "BUY", "kind": "grid", "price": round(px, 4),
                    "shares": qty, "level": level,
                    "note": f"买入 1 格 @ {px:.2f}(档价 {buy_line:.2f}{', 开盘越线' if px != buy_line else ''})",
                    "cash": round(cash, 2), "shares_after": shares, "cash_flow": round(-need, 2),
                    "next_buy": lines[level - 1] if level - 1 >= 0 else None,
                    "next_sell": lines[level + 1] if level + 1 < len(lines) else None,
                })
        elif sell_hit and sell_line is not None:
            px = max(sell_line, b.open)
            keep_shares = keep_lots * qty
            if shares - qty < keep_shares:
                # 保留底仓: 卖到下限就不再卖(不追高也不清仓)
                pass
            elif shares < qty:
                failures.append(f"{b.date} 库存不足(需 {qty}, 持 {shares})")
                stopped = failures[-1]
            else:
                proceeds = sell_cash(px, qty, fees)
                cash += proceeds
                shares -= qty
                level += 1
                trades.append({
                    "date": b.date, "action": "SELL", "kind": "grid", "price": round(px, 4),
                    "shares": qty, "level": level,
                    "note": f"卖出 1 格 @ {px:.2f}(档价 {sell_line:.2f}{', 开盘越线' if px != sell_line else ''})",
                    "cash": round(cash, 2), "shares_after": shares, "cash_flow": round(proceeds, 2),
                    "next_buy": lines[level - 1] if level - 1 >= 0 else None,
                    "next_sell": lines[level + 1] if level + 1 < len(lines) else None,
                })
        equity.append({"date": b.date, "equity": round(cash + shares * b.close, 2), "close": b.close})
        if stopped:
            break

        # 止损(可选): 收盘触发清仓; 当日刚买入则顺延到下一交易日(不违反 T+1)
        if stop_mode != "none" and shares > 0 and trades[-1]["date"] != b.date:
            equity_now = cash + shares * b.close
            hit = False
            if stop_mode == "line":
                hit = b.close < lines[0] * (1 - stop_pct)
            elif stop_mode == "capital":
                hit = equity_now < capital * (1 - stop_pct)
            if hit:
                proceeds = sell_cash(b.close, shares, fees)
                cash += proceeds
                stop_triggered = True
                trades.append({
                    "date": b.date, "action": "SELL", "kind": "stop", "price": round(b.close, 4),
                    "shares": shares, "level": level,
                    "note": (f"止损清仓 {shares} 股 @ {b.close:.2f}("
                             + (f"收盘跌破下沿线 {lines[0]:.2f} 的 {stop_pct * 100:.0f}%"
                                if stop_mode == "line" else f"浮亏达本金 {stop_pct * 100:.0f}%") + ")"),
                    "cash": round(cash, 2), "shares_after": 0, "cash_flow": round(proceeds, 2),
                })
                shares = 0
                equity[-1] = {"date": b.date, "equity": round(cash, 2), "close": b.close}
                stopped = f"{b.date} 触发止损, 已清仓离场(等待重新选区间定价)"
                break

    if entry_px is None:
        return {"ok": False, "reason": "回放区间内未能建仓", "trades": [], "equity": [], "ambiguous": 0, "failures": []}

    lots = attach_pnl(trades)
    held = sum(lot[0] for lot in lots)
    avg_cost = (sum(lot[1] for lot in lots) / held) if held > config.EPS else None
    end_equity = equity[-1]["equity"] if equity else capital
    net = end_equity / capital - 1.0
    bench = (base_shares * (bars[len(equity) - 1].close - entry_px)) / capital if base_shares else 0.0
    peak = -1e18
    maxdd = 0.0
    for e in equity:
        peak = max(peak, e["equity"])
        if peak > 0:
            maxdd = max(maxdd, 1.0 - e["equity"] / peak)
    round_trips = sum(1 for t in trades if t["action"] == "SELL" and t["kind"] != "stop")
    seg_days = trading_days if trading_days else [b.date for b in bars]
    tradable = len(bars)
    ratio = tradable / len(seg_days) if seg_days else 0.0
    last_bar = bars[len(equity) - 1] if equity else bars[-1]
    return {
        "ok": True,
        "reason": stopped or "",
        "stopped": bool(stopped),
        "stop_triggered": stop_triggered,
        "trades": trades,
        "equity": equity,
        "ambiguous": ambiguous,
        "failures": failures,
        "entry": {"date": trades[0]["date"], "price": entry_px, "shares": base_shares, "level": center_idx},
        "position": {"shares": shares, "cash": round(cash, 2),
                     "avg_cost": round(avg_cost, 4) if avg_cost is not None else None,
                     "as_of": last_bar.date, "close": last_bar.close},
        "metrics": {
            "final_equity": round(end_equity, 2),
            "net_pct": round(net, 6),
            "bench_pct": round(bench, 6),
            "excess_pct": round(net - bench, 6),
            "maxdd_pct": round(maxdd, 6),
            "round_trips": round_trips,
            "trades": len(trades),
            "tradable_days": tradable,
            "calendar_days": len(seg_days),
            "tradable_ratio": round(ratio, 4),
            "ambiguous_days": ambiguous,
            "ambiguous_ratio": round(ambiguous / max(1, tradable - 1), 4),
            "cash_end": round(cash, 2),
            "shares_end": shares,
        },
    }


def segment_verdict(m: dict) -> dict:
    """段内判据(选模板段与三个验证段共用)。"""
    fails: list[str] = []
    if m["net_pct"] < config.SEG_NET_MIN:
        fails.append(f"扣费净收益 {m['net_pct'] * 100:.2f}% < 0.1%")
    if m["excess_pct"] < config.SEG_EXCESS_MIN:
        fails.append(f"超额 {m['excess_pct'] * 100:.2f}% < 0.1%")
    if m["maxdd_pct"] > config.SEG_MAXDD_MAX:
        fails.append(f"最大回撤 {m['maxdd_pct'] * 100:.2f}% > 8%")
    if m["round_trips"] < config.SEG_MIN_ROUND_TRIPS:
        fails.append(f"完整往返 {m['round_trips']} 轮 < 2 轮")
    if m["tradable_ratio"] < config.SEG_TRADABLE_RATIO_MIN:
        fails.append(f"可交易日占比 {m['tradable_ratio'] * 100:.0f}% < 70%")
    if m["ambiguous_ratio"] > config.SEG_AMBIGUOUS_MAX:
        fails.append(f"双向穿线不明 {m['ambiguous_days']} 天 > 可交易日×25%")
    return {"ok": not fails, "fails": fails}


# ---------------------------------------------------------------- 稳健筛选

def _quarters(bars: list[Bar]) -> tuple[list[Bar], list[Bar], list[Bar]]:
    """前 25% 估线 / 次 25% 选模板 / 后 50% 验证。"""
    n = len(bars)
    i1 = max(1, int(n * config.SEG_EST_RATIO))
    i2 = max(i1 + 1, int(n * (config.SEG_EST_RATIO + config.SEG_PICK_RATIO)))
    return bars[:i1], bars[i1:i2], bars[i2:]


def _segment_eval(bars: list[Bar], grid: dict, capital: float, fees: Fees,
                  trading_days: list[str] | None = None,
                  gap_thr: float = config.GAP_STOCK,
                  stop_mode: str = "none", stop_pct: float = 0.0,
                  keep_lots: int = 0) -> dict:
    """单段演练: 段内用冻结的线与仓位独立起账(止损口径与最终回放一致)。"""
    sized = size_position(grid, capital, fees)
    if not sized.get("ok"):
        return {"ok": False, "reason": sized.get("reason", "仓位不成立"), "sizing": sized}
    res = replay(bars, grid, sized["qty"], capital, fees, trading_days=trading_days,
                 gap_thr=gap_thr, stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots)
    fails: list[str] = [] if res.get("ok") else [str(res.get("reason") or "未能回放")]
    if not fails:
        fails = [str(x) for x in segment_verdict(res["metrics"])["fails"]]
    if res.get("failures"):  # 资金不足/库存不足: 直接判不合格
        fails = [*fails, *[str(x) for x in res["failures"]]]
    return {"ok": bool(res.get("ok")) and not fails, "reason": "; ".join(fails),
            "sizing": sized, "metrics": res.get("metrics"), "trades": len(res.get("trades") or []),
            "stopped": res.get("stopped", False), "grid": grid, "fails": fails}


def robust_screen(bars: list[Bar], capital: float, fees: Fees, tick: float,
                  gap_thr: float = config.GAP_STOCK,
                  stop_mode: str = "none", stop_pct: float = 0.0,
                  keep_lots: int = 0) -> dict:
    """稳健筛选: 前 25% 估线 → 次 25% 选模板 → 后 50% 三段独立验证。

    - 六种组合 (4/6/8 格 × 0.8/1.1) 全部在"选模板段"内模拟;
    - 合格者优先取回撤最小, 平手取扣费超额较高;
    - 验证段全部通过才算稳健; 任一失败即整体失败(不挑最好看的一段)。
    """
    est, pick, rest = _quarters(bars)
    candidates: list[dict] = []
    trend_fail: str | None = None
    for n_grid, coef in config.TEMPLATES_SIX:
        grid = price_grid(est, n_grid, coef, tick)
        trend = trend_check(est, grid)
        if not trend["ok"]:
            candidates.append({"n_grid": n_grid, "width_coef": coef, "ok": False,
                               "reason": f"估线段趋势排除: {trend['reason']}", "trend": trend})
            trend_fail = trend_fail or f"估线段趋势排除({trend['reason']})"
            continue
        cell = _segment_eval(pick, grid, capital, fees, gap_thr=gap_thr,
                             stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots)
        candidates.append({
            "n_grid": n_grid, "width_coef": coef, "ok": cell["ok"], "reason": cell["reason"],
            "trend": trend, "d": grid["d"], "qty": cell["sizing"].get("qty", 0),
            "metrics": cell.get("metrics"),
        })
    passed = [c for c in candidates if c["ok"]]
    if not passed:
        return {"status": "fail", "reason": "六种组合在选模板段均未通过", "candidates": candidates,
                "trend": trend_fail}
    passed.sort(key=lambda c: (c["metrics"]["maxdd_pct"], -c["metrics"]["excess_pct"]))
    chosen = passed[0]
    n_grid, coef = chosen["n_grid"], chosen["width_coef"]

    segs: list[dict] = []
    idx = len(est) + len(pick)
    part = max(1, len(rest) // config.SEG_VALIDATE_PARTS)
    bounds = []
    for k in range(config.SEG_VALIDATE_PARTS):
        s = k * part
        e = len(rest) if k == config.SEG_VALIDATE_PARTS - 1 else (k + 1) * part
        bounds.append((s, e))
    for k, (s, e) in enumerate(bounds):
        seg_bars = rest[s:e]
        hist = bars[: idx + s]
        if not seg_bars or not hist:
            segs.append({"index": k + 1, "ok": False, "reason": "区间为空"})
            continue
        grid = price_grid(hist, n_grid, coef, tick)
        trend = trend_check(hist, grid)
        if not trend["ok"]:
            segs.append({"index": k + 1, "ok": False, "reason": f"趋势排除: {trend['reason']}",
                         "first": seg_bars[0].date, "last": seg_bars[-1].date, "trend": trend,
                         "lines": grid["lines"], "d": grid["d"], "qty": 0})
            continue
        cell = _segment_eval(seg_bars, grid, capital, fees, gap_thr=gap_thr,
                             stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots)
        segs.append({
            "index": k + 1, "ok": cell["ok"], "reason": cell["reason"],
            "first": seg_bars[0].date, "last": seg_bars[-1].date,
            "lines": grid["lines"], "d": grid["d"], "qty": cell["sizing"].get("qty", 0),
            "metrics": cell.get("metrics"), "trend": trend,
        })
    all_ok = all(s.get("ok") for s in segs) and len(segs) == config.SEG_VALIDATE_PARTS
    return {
        "status": "pass" if all_ok else "fail",
        "reason": "" if all_ok else "; ".join(f"验证段{s['index']}: {s.get('reason', '')}" for s in segs if not s.get("ok")),
        "candidates": candidates,
        "chosen": {"n_grid": n_grid, "width_coef": coef},
        "segments": segs,
        "pick_metrics": chosen.get("metrics"),
        "trend": trend_fail,
    }


# ---------------------------------------------------------------- 计划编排

def build_plan(
    bars_all: list[Bar],
    trading_days: list[str],
    capital: float,
    fees: Fees,
    kind: str,
    tick: float,
    sel_start: str,
    sel_end: str,
    replay_start: str,
    stop_mode: str = config.STOP_MODE_DEFAULT,
    stop_pct: float | None = None,
    keep_lots: int = 0,
) -> dict:
    """完整计划: 定价 → 稳健筛选 → 参考线兜底 → 回放。全部为确定性计算。"""
    if stop_mode not in config.STOP_MODES:
        stop_mode = "none"
    stop_pct = (config.STOP_LINE_PCT if stop_mode == "line" else config.STOP_CAPITAL_PCT) \
        if stop_pct is None else stop_pct
    sel_all = [b for b in bars_all if sel_start <= b.date <= sel_end]
    notes: list[str] = []
    out: dict = {
        "rules_version": config.RULES_VERSION,
        "selection": {"start": sel_start, "end": sel_end, "days": len(sel_all),
                      "first": sel_all[0].date if sel_all else None,
                      "last": sel_all[-1].date if sel_all else None},
        "can_replay": False,
        "block_reason": "",
        "notes": notes,
    }
    if not sel_all:
        out["block_reason"] = "定价区间内没有可交易日"
        return out
    breaks = analyze_breaks(sel_all, kind)
    out["breaks"] = {
        "real_gaps": breaks["real_gaps"],
        "events": breaks["events"],
        "blocks": breaks["blocks"],
        "minors": breaks["minors"],
    }
    if breaks["real_gaps"]:
        notes.append(
            "真实跳空(前收已核实一致, 保留真实波动): "
            + ", ".join(f"{g['date']} {g['gap'] * 100:+.2f}%" for g in breaks["real_gaps"][:6])
        )
    if breaks["minors"]:
        notes.append(
            f"检出 {len(breaks['minors'])} 次 <{config.ADJ_EVENT_TOL * 100:.1f}% 的前收微调(分红), 视为价格连续"
        )
    if breaks["blocks"]:
        out["block_reason"] = "前收断点无法核实: " + ", ".join(f"{b['date']}({b['gap'] * 100:+.2f}%)" for b in breaks["blocks"][:4])
        return out

    sel = adjust_bars(sel_all, breaks["events"], tick) if breaks["events"] else sel_all
    if breaks["events"]:
        notes.append(
            "定价期检出前收基准变化, 事件前价格已按 新前收÷上一收盘 连乘折算到终点口径; "
            "该线仅供参照, 不据此声称稳健验证通过"
        )

    n_days = len(sel)
    out["can_price"] = n_days >= config.MIN_BARS_LINES
    if not out["can_price"]:
        out["block_reason"] = f"定价区间仅 {n_days} 根日K, 少于 {config.MIN_BARS_LINES} 根不出线"
        return out

    robust: dict = {"status": "skip", "reason": "", "candidates": [], "segments": []}
    if breaks["events"]:
        robust["reason"] = "定价期存在已核实的前收基准变化, 不做稳健认定"
    elif n_days < config.MIN_BARS_TEMPLATES:
        robust["reason"] = f"仅 {n_days} 根(30~119), 只尝试 4 格系数 1 的参考方案"
    else:
        robust = robust_screen(sel, capital, fees, tick,
                               gap_thr=config.GAP_ETF if kind == "etf" else config.GAP_STOCK,
                               stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots)
    out["robust"] = robust

    # 选定最终线: 稳健通过用稳健模板; 否则按固定顺序取首个满足资金/成本/风险约束的参考方案
    final_grid: dict | None = None
    grade = "仅供参考"
    if robust.get("status") == "pass":
        ch = robust["chosen"]
        final_grid = price_grid(sel, ch["n_grid"], ch["width_coef"], tick)
        grade = "稳健筛选通过"
    else:
        order = config.FALLBACK_ORDER if n_days >= config.MIN_BARS_TEMPLATES else (config.TEMPLATE_NEUTRAL,)
        for n_grid, coef in order:
            g = price_grid(sel, n_grid, coef, tick)
            if g["d"] <= 0:
                continue
            if size_position(g, capital, fees).get("ok"):
                final_grid = g
                break
        if final_grid is None:
            out["can_price"] = False
            out["block_reason"] = "参考方案亦不满足整手资金/成本/风险约束, 不出线"
            return out
    out["grade"] = grade
    out["grid"] = final_grid
    out["line_rows"] = line_rows(final_grid)
    sized = size_position(final_grid, capital, fees)
    out["sizing"] = sized

    # 定价终点 → 回放开始日: 只检查断点, 不交易(已核实基准变化按因子折算档价)
    lines = list(final_grid["lines"])
    btwn = [b for b in bars_all if sel_end < b.date < replay_start]
    if btwn:
        bb = analyze_breaks(btwn, kind)
        if bb["blocks"]:
            out["block_reason"] = "定价终点与回放开始日之间存在无法核实的前收断点: " + ", ".join(
                f"{b['date']}({b['gap'] * 100:+.2f}%)" for b in bb["blocks"][:3]
            )
            return out
        if bb["events"]:
            f = 1.0
            for e in bb["events"]:
                f *= e["factor"]
            nd = _decimals(tick)
            lines = [round(x * f, nd) for x in lines]
            final_grid = dict(final_grid, lines=lines, anchor=lines[final_grid["n_grid"] // 2],
                              d=round(lines[1] - lines[0], nd))
            out["grid"] = final_grid
            out["line_rows"] = line_rows(final_grid)
            notes.append(f"回放开始前有基准变化(×{f:.5f}), 档价已折算到回放口径")

    replay_bars = [b for b in bars_all if b.date >= replay_start]
    if replay_start <= sel_end:
        out["block_reason"] = "回放开始日必须严格晚于定价区间终点"
        return out
    if not replay_bars:
        out["block_reason"] = "回放开始日之后没有行情数据(数据截止日之后)"
        return out
    days = [d for d in trading_days if replay_start <= d <= replay_bars[-1].date]
    single = size_position(final_grid, capital, fees)
    if not single.get("ok"):
        out["block_reason"] = single.get("reason", "仓位不成立")
        return out
    res = replay(replay_bars, final_grid, single["qty"], capital, fees, trading_days=days,
                 gap_thr=config.GAP_ETF if kind == "etf" else config.GAP_STOCK,
                 stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots)
    out["stop"] = {"mode": stop_mode, "pct": stop_pct, "keep_lots": keep_lots}
    out["replay"] = res
    if res.get("ok"):
        out["can_replay"] = True
        out["replay_verdict"] = segment_verdict(res["metrics"])
        if res.get("failures"):
            out["replay_verdict"] = {"ok": False, "fails": [*out["replay_verdict"]["fails"], *res["failures"]]}
        trades = res.get("trades") or []
        level = trades[-1]["level"] if trades else final_grid["n_grid"] // 2
        out["current_level"] = level
        out["next_buy"] = lines[level - 1] if level - 1 >= 0 else None
        out["next_sell"] = lines[level + 1] if level + 1 < len(lines) else None
        pos = res.get("position") or {}
        close = pos.get("close")
        nb, ns = out["next_buy"], out["next_sell"]
        held = int(pos.get("shares") or 0)
        out["guidance"] = {
            "as_of": pos.get("as_of"),
            "close": close,
            "shares": held,
            "avg_cost": pos.get("avg_cost"),
            "cash": pos.get("cash"),
            "next_buy": nb,
            "next_sell": ns,
            "buy_shares": single["qty"] if nb is not None and not res.get("stop_triggered") else 0,
            "buy_cash": round(buy_cash(nb, single["qty"], fees), 2) if nb is not None else None,
            "sell_shares": min(single["qty"], held) if ns is not None else 0,
            "dist_buy_pct": round(nb / close - 1, 5) if nb and close else None,
            "dist_sell_pct": round(ns / close - 1, 5) if ns and close else None,
            "in_grid": bool(close is not None and lines[0] <= close <= lines[-1]),
            "above_top": bool(close is not None and close > lines[-1]),
            "below_bottom": bool(close is not None and close < lines[0]),
            "stop_triggered": bool(res.get("stop_triggered")),
            "stopped": bool(res.get("stopped")),
            "stop_reason": res.get("reason") if res.get("stopped") else "",
        }
    else:
        out["block_reason"] = res.get("reason", "无法回放")
    return out