from __future__ import annotations

from mabuy.config import RF, TRADING_DAYS_PER_YEAR
from mabuy.models import _cal_days, _Result


def _years(dates: list[str]) -> float:
    return max(_cal_days(dates[0], dates[-1]) / 365.25, 1e-9) if len(dates) > 1 else 1e-9


def _rets(curve: list[float]) -> list[float]:
    return [curve[i] / curve[i - 1] - 1 for i in range(1, len(curve))]


def _cagr(curve: list[float], dates: list[str]) -> float:
    if len(curve) < 2 or curve[0] <= 0:
        return 0.0
    return (curve[-1] / curve[0]) ** (1 / _years(dates)) - 1


def _mdd_info(curve: list[float], dates: list[str]) -> dict:
    """回撤画像: 最大回撤 + 峰/谷/恢复日 + 最长水下期 + 水下时间占比。"""
    if len(curve) < 2:
        return {
            "mdd": 0.0,
            "peak_date": "",
            "trough_date": "",
            "recover_date": "",
            "mdd_years": 0.0,
            "longest_underwater_years": 0.0,
            "underwater_pct": 0.0,
        }
    peak, peak_i, mdd, mdd_pi, mdd_ti = curve[0], 0, 0.0, 0, 0
    for i, v in enumerate(curve):
        if v > peak:
            peak, peak_i = v, i
        dd = v / peak - 1
        if dd < mdd:
            mdd, mdd_pi, mdd_ti = dd, peak_i, i
    recover_i = next((j for j in range(mdd_ti, len(curve)) if curve[j] >= curve[mdd_pi]), None)
    longest, cur_peak, cur_start = 0, curve[0], 0
    for i, v in enumerate(curve):
        if v >= cur_peak:
            longest = max(longest, i - cur_start)
            cur_peak, cur_start = v, i
        cur_peak = max(cur_peak, v)
    longest = max(longest, len(curve) - cur_start)
    run_max, under = curve[0], 0
    for v in curve:
        run_max = max(run_max, v)
        if v < run_max:
            under += 1
    return {
        "mdd": mdd,
        "peak_date": dates[mdd_pi],
        "trough_date": dates[mdd_ti],
        "recover_date": dates[recover_i] if recover_i is not None else None,
        "mdd_years": (_cal_days(dates[mdd_pi], dates[recover_i if recover_i is not None else -1]) / 365.25),
        "longest_underwater_years": longest / TRADING_DAYS_PER_YEAR,
        "underwater_pct": under / len(curve),
    }


def _curve_metrics(curve: list[float], dates: list[str]) -> dict:
    if len(curve) < 2:
        return {}
    r = _rets(curve)
    n = len(r)
    mu = sum(r) / n
    sd = (sum((x - mu) ** 2 for x in r) / (n - 1)) ** 0.5 if n > 1 else 0.0
    dn = [x for x in r if x < 0]
    dsd = (sum(x * x for x in dn) / n) ** 0.5 if dn else 0.0
    mdd = _mdd_info(curve, dates)
    cagr = _cagr(curve, dates)
    return {
        "window": f"{dates[0]}~{dates[-1]}",
        "start": dates[0],
        "end": dates[-1],
        "days": len(curve),
        "years": _years(dates),
        "total_ret": curve[-1] / curve[0] - 1,
        "cagr": cagr,
        "vol": sd * (TRADING_DAYS_PER_YEAR**0.5),
        "sharpe": (mu - RF / TRADING_DAYS_PER_YEAR) / sd * (TRADING_DAYS_PER_YEAR**0.5) if sd else 0.0,
        "sortino": (mu - RF / TRADING_DAYS_PER_YEAR) / dsd * (TRADING_DAYS_PER_YEAR**0.5) if dsd else 0.0,
        **mdd,
        "calmar": cagr / abs(mdd["mdd"]) if mdd["mdd"] < 0 else 0.0,
    }


def build_response(res: _Result) -> dict:
    """把回测结果整理成前端可直接渲染的 JSON(价格 4 位小数, 指标 6 位)。"""
    bars, p = res.bars, res.p
    if not res.equity:
        return {"ready": False, "hint": f"数据不足: 需要至少 {p.ma + 5} 根K线才能计算 MA{p.ma} 并留出信号窗口"}
    n = len(res.dates)
    off = res.first_i  # equity/ma 序列相对 bars 的偏移
    closes = [b["close"] for b in bars]

    eq = res.equity
    bh = res.bh_curve
    dd = []
    peak = eq[0]
    for v in eq:
        peak = max(peak, v)
        dd.append(round((v / peak - 1) * 100, 3))
    dd_bh = []
    peak = bh[0]
    for v in bh:
        peak = max(peak, v)
        dd_bh.append(round((v / peak - 1) * 100, 3))

    closed = [t for t in res.trades if t.exit_i >= 0]
    wins = [t for t in closed if t.exit_px > t.entry_px]
    losses = [t for t in closed if t.exit_px <= t.entry_px]
    gw = sum(t.exit_px / t.entry_px - 1 for t in wins)
    gl = -sum(t.exit_px / t.entry_px - 1 for t in losses)

    m = _curve_metrics(eq, res.dates)
    bm = _curve_metrics(bh, res.dates)
    m["exposure"] = sum(1 for x in res.in_pos if x) / len(res.in_pos)
    m["n_trades"] = len(closed)
    m["win_rate"] = len(wins) / len(closed) if closed else 0.0
    m["avg_win"] = gw / len(wins) if wins else 0.0
    m["avg_loss"] = -gl / len(losses) if losses else 0.0
    m["profit_factor"] = (gw / gl) if gl > 0 else None  # gl=0 且 gw>0 → 无穷大, 用 None 交给前端渲染为 ∞
    m["profit_factor_inf"] = bool(gl <= 0 and gw > 0)
    m["expectancy"] = (gw - gl) / len(closed) if closed else 0.0
    m["avg_hold_days"] = sum(t.exit_i - t.entry_i for t in closed) / len(closed) if closed else 0.0
    m["max_hold_days"] = max((t.exit_i - t.entry_i for t in closed), default=0)
    m["max_lock_years"] = max((_cal_days(t.entry_date, t.exit_date) / 365.25 for t in closed), default=0.0)
    m["worst_trough"] = min((t.trough_close / t.entry_px - 1 for t in closed), default=0.0)
    m["avg_peak_gain"] = sum(t.peak_close / t.entry_px - 1 for t in closed) / len(closed) if closed else 0.0
    m["trades_per_year"] = len(closed) / m["years"] if m.get("years") else 0.0
    m["excess_cagr"] = m["cagr"] - bm.get("cagr", 0.0)
    m["excess_total"] = m["total_ret"] - bm.get("total_ret", 0.0)
    # 信息比率(策略与基准日收益差)
    if len(eq) == len(bh) and len(eq) > 3:
        rs, rb = _rets(eq), _rets(bh)
        d = [a - b for a, b in zip(rs, rb)]
        mu = sum(d) / len(d)
        sd = (sum((x - mu) ** 2 for x in d) / (len(d) - 1)) ** 0.5
        m["info_ratio"] = mu / sd * (TRADING_DAYS_PER_YEAR**0.5) if sd else 0.0
    else:
        m["info_ratio"] = 0.0

    trades = []
    for t in res.trades:
        d20 = closes[t.exit_i + 20] / t.exit_px - 1 if 0 <= t.exit_i and t.exit_i + 20 < len(closes) else None
        d60 = closes[t.exit_i + 60] / t.exit_px - 1 if 0 <= t.exit_i and t.exit_i + 60 < len(closes) else None
        trades.append(
            {
                "signal_date": t.signal_date,
                "entry_date": t.entry_date,
                "entry_px": round(t.entry_px, 4),
                "entry_raw": round(t.entry_raw, 4),
                "exit_date": t.exit_date or None,
                "exit_px": round(t.exit_px, 4) if t.exit_px else None,
                "exit_raw": round(t.exit_raw, 4) if t.exit_raw else None,
                "ret": t.exit_px / t.entry_px - 1 if t.exit_px else None,
                "days": t.exit_i - t.entry_i if t.exit_i >= 0 else None,
                "lock_years": round(_cal_days(t.entry_date, t.exit_date) / 365.25, 2) if t.exit_i >= 0 else None,
                "reason": t.reason or "持仓中",
                "peak": t.peak_close / t.entry_px - 1,
                "trough": t.trough_close / t.entry_px - 1,
                "drift20": d20,
                "drift60": d60,
                "open": t.exit_i < 0,
            }
        )

    r4 = lambda x: None if x is None else round(x, 4)
    return {
        "ready": True,
        "params": {
            "ma": p.ma,
            "exit_rule": p.exit_rule,
            "target_pct": p.target_pct,
            "hard_stop_pct": p.hard_stop_pct,
            "trail_pct": p.trail_pct,
            "max_hold": p.max_hold,
            "exit_ma": p.exit_ma,
            "cost": p.cost,
            "cash_rate": p.cash_rate,
            "signal": p.signal,
            "entry_buffer_pct": p.entry_buffer_pct,
            "entry_timing": p.entry_timing,
            "exit_timing": p.exit_timing,
            "start": p.start,
            "end": p.end,
        },
        "series": {
            "dates": res.dates,
            "close": [r4(c) for c in closes[off:]],
            "open": [r4(b["open"]) for b in bars[off:]],
            "high": [r4(b["high"]) for b in bars[off:]],
            "low": [r4(b["low"]) for b in bars[off:]],
            "raw_close": [r4(b.get("raw_close")) for b in bars[off:]],
            "ma": [r4(v) for v in res.ma[off:]],
            "pe": [b.get("pe") for b in bars[off:]],
            "equity": [round(v, 6) for v in eq],
            "bh": [round(v, 6) for v in bh],
            "drawdown": dd,
            "bh_drawdown": dd_bh,
            "in_pos": res.in_pos,
        },
        "metrics": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in m.items()},
        "benchmark": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in bm.items()},
        "trades": trades,
        "n": n,
    }
