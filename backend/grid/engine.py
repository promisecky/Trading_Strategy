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

from grid import config
from grid.conditions import adjust_bars, analyze_breaks, trend_check
from grid.pricing import (
    Bar,
    Fees,
    _decimals,
    atr_pct,
    buy_cash,
    floor_tick,
    line_rows,
    pct_linear,
    price_grid,
    quantize,
    sell_cash,
    size_position,
    weakest_round_net,
)
from grid.screen import _quarters, _segment_eval, robust_screen, segment_verdict
from grid.simulation import attach_pnl, replay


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
    stop_pct = (
        (config.STOP_LINE_PCT if stop_mode == "line" else config.STOP_CAPITAL_PCT) if stop_pct is None else stop_pct
    )
    sel_all = [b for b in bars_all if sel_start <= b.date <= sel_end]
    notes: list[str] = []
    out: dict = {
        "rules_version": config.RULES_VERSION,
        "selection": {
            "start": sel_start,
            "end": sel_end,
            "days": len(sel_all),
            "first": sel_all[0].date if sel_all else None,
            "last": sel_all[-1].date if sel_all else None,
        },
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
        out["block_reason"] = "前收断点无法核实: " + ", ".join(
            f"{b['date']}({b['gap'] * 100:+.2f}%)" for b in breaks["blocks"][:4]
        )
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
        robust = robust_screen(
            sel,
            capital,
            fees,
            tick,
            gap_thr=config.GAP_ETF if kind == "etf" else config.GAP_STOCK,
            stop_mode=stop_mode,
            stop_pct=stop_pct,
            keep_lots=keep_lots,
        )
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
            final_grid = dict(
                final_grid, lines=lines, anchor=lines[final_grid["n_grid"] // 2], d=round(lines[1] - lines[0], nd)
            )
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
    res = replay(
        replay_bars,
        final_grid,
        single["qty"],
        capital,
        fees,
        trading_days=days,
        gap_thr=config.GAP_ETF if kind == "etf" else config.GAP_STOCK,
        stop_mode=stop_mode,
        stop_pct=stop_pct,
        keep_lots=keep_lots,
    )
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


__all__ = [
    "Bar",
    "Fees",
    "_quarters",
    "_segment_eval",
    "adjust_bars",
    "analyze_breaks",
    "atr_pct",
    "attach_pnl",
    "build_plan",
    "buy_cash",
    "floor_tick",
    "line_rows",
    "pct_linear",
    "price_grid",
    "quantize",
    "replay",
    "robust_screen",
    "segment_verdict",
    "sell_cash",
    "size_position",
    "trend_check",
    "weakest_round_net",
]
