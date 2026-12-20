from __future__ import annotations

from statistics import median

from grid import config
from grid.pricing import Bar, _decimals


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
            events.append({"date": b.date, "factor": round(b.adj_factor, 6), "note": "前收基准变化(除权/送转)"})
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
