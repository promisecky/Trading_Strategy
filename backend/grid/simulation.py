from __future__ import annotations

from grid import config
from grid.pricing import Bar, Fees, buy_cash, sell_cash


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


def replay(
    bars: list[Bar],
    grid: dict,
    qty: int,
    capital: float,
    fees: Fees,
    trading_days: list[str] | None = None,
    entry_gate: bool = True,
    gap_thr: float = config.GAP_STOCK,
    stop_mode: str = "none",
    stop_pct: float = 0.0,
    keep_lots: int = 0,
) -> dict:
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
        if (
            b.prev_close is None
            and i > 0
            and bars[i - 1].close > 0
            and abs(b.open / bars[i - 1].close - 1.0) >= gap_thr
        ):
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
                    "trades": [],
                    "equity": [],
                    "ambiguous": 0,
                    "failures": [],
                }
            need = buy_cash(b.open, base_shares, fees)
            if need > cash + config.EPS:
                return {
                    "ok": False,
                    "reason": f"{b.date} 建底仓需 {need:.0f} 元, 超过本金 {cash:.0f} 元",
                    "trades": [],
                    "equity": [],
                    "ambiguous": 0,
                    "failures": [],
                }
            cash -= need
            shares += base_shares
            entry_px = b.open
            trades.append(
                {
                    "date": b.date,
                    "action": "BUY",
                    "kind": "base",
                    "price": round(b.open, 4),
                    "shares": base_shares,
                    "level": center_idx,
                    "note": f"建底仓 {base_shares} 股 @ {b.open:.2f}(锚线 {anchor:.2f})",
                    "cash": round(cash, 2),
                    "shares_after": shares,
                    "cash_flow": round(-need, 2),
                }
            )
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
                trades.append(
                    {
                        "date": b.date,
                        "action": "BUY",
                        "kind": "grid",
                        "price": round(px, 4),
                        "shares": qty,
                        "level": level,
                        "note": f"买入 1 格 @ {px:.2f}(档价 {buy_line:.2f}{', 开盘越线' if px != buy_line else ''})",
                        "cash": round(cash, 2),
                        "shares_after": shares,
                        "cash_flow": round(-need, 2),
                        "next_buy": lines[level - 1] if level - 1 >= 0 else None,
                        "next_sell": lines[level + 1] if level + 1 < len(lines) else None,
                    }
                )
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
                trades.append(
                    {
                        "date": b.date,
                        "action": "SELL",
                        "kind": "grid",
                        "price": round(px, 4),
                        "shares": qty,
                        "level": level,
                        "note": f"卖出 1 格 @ {px:.2f}(档价 {sell_line:.2f}{', 开盘越线' if px != sell_line else ''})",
                        "cash": round(cash, 2),
                        "shares_after": shares,
                        "cash_flow": round(proceeds, 2),
                        "next_buy": lines[level - 1] if level - 1 >= 0 else None,
                        "next_sell": lines[level + 1] if level + 1 < len(lines) else None,
                    }
                )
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
                trades.append(
                    {
                        "date": b.date,
                        "action": "SELL",
                        "kind": "stop",
                        "price": round(b.close, 4),
                        "shares": shares,
                        "level": level,
                        "note": (
                            f"止损清仓 {shares} 股 @ {b.close:.2f}("
                            + (
                                f"收盘跌破下沿线 {lines[0]:.2f} 的 {stop_pct * 100:.0f}%"
                                if stop_mode == "line"
                                else f"浮亏达本金 {stop_pct * 100:.0f}%"
                            )
                            + ")"
                        ),
                        "cash": round(cash, 2),
                        "shares_after": 0,
                        "cash_flow": round(proceeds, 2),
                    }
                )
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
        "position": {
            "shares": shares,
            "cash": round(cash, 2),
            "avg_cost": round(avg_cost, 4) if avg_cost is not None else None,
            "as_of": last_bar.date,
            "close": last_bar.close,
        },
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
