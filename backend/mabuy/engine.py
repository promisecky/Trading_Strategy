"""破线买入策略回测引擎(生产版, 由 _tmp_ma250_backtest.py 实验引擎移植)。

不可动摇的四条约定(与实验期一致, 变更须重跑 tests/test_mabuy.py):
  1. 防前视: 信号在 bar t 收盘后计算, 只允许使用 ≤t 的数据(均线/持仓期峰值/持仓天数);
  2. 成交时点: 默认 t+1 开盘(实盘最早可执行); 提供 t 收盘(乐观上界)/t+1 收盘(保守);
     止损/止盈可选 intraday 真实挂单(跳空穿越按开盘价成交, 同日双向触及按不利侧);
  3. T+1: 买入当日不可卖, 出场条件只在 i > entry_bar 上评估;
  4. 口径: 收益用等比全收益(分红按除息日前收盘再投资); 展示用等比前复权 qfq
     (= TR / 末日因子), 两者只差一个常数, 故 MA 交叉信号与全部收益指标完全等价。
"""

from __future__ import annotations

from mabuy.config import TRADING_DAYS_PER_YEAR
from mabuy.models import EXIT_RULES, TIMINGS, Params, _cal_days, _Result, _Trade, ma_series, to_qfq
from mabuy.performance import _curve_metrics, _mdd_info, build_response


def run_backtest(bars_all: list[dict], p: Params) -> _Result:
    """单次回测。bars_all 为库内规范序列(TR 口径), 内部按需转 qfq 展示口径。"""
    p.validate()
    bars = [b for b in bars_all if (not p.start or b["date"] >= p.start) and (not p.end or b["date"] <= p.end)]
    disp = to_qfq(bars)  # 展示/成交口径: 等比前复权(与 TR 只差常数, 指标等价)
    n = len(disp)
    res = _Result(p=p, bars=disp)
    if n < p.ma + 5:
        return res

    def sig_close(i: int) -> float:
        return (disp[i].get("raw_close") or disp[i]["close"]) if p.signal == "raw" else disp[i]["close"]

    sclose = [sig_close(i) for i in range(n)]
    ma = ma_series(sclose, p.ma)
    need_ex = p.exit_rule == "ma_cross_up"
    ma_ex = ma_series(sclose, p.exit_ma) if need_ex else ma
    buf = p.entry_buffer_pct / 100
    below = [mean is not None and sclose[i] < mean * (1 - buf) for i, mean in enumerate(ma)]
    below_x = [mean is not None and sclose[i] < mean for i, mean in enumerate(ma_ex)]
    res.ma = ma

    first = max(p.ma, p.exit_ma if need_ex else 0)
    while first < n and (ma[first] is None or (need_ex and ma_ex[first] is None)):
        first += 1
    res.first_i = first
    if first >= n - 1:
        return res

    cash_daily = (1 + p.cash_rate) ** (1 / TRADING_DAYS_PER_YEAR) - 1
    cash, shares = 1.0, 0.0
    pending: str | None = None
    pending_reason = ""
    levels: dict[str, float] = {}
    cur: _Trade | None = None
    last_exit_i = -(10**9)

    def entry_cond(i: int) -> bool:
        return bool(i > first and ma[i] is not None and ma[i - 1] is not None and below[i] and not below[i - 1])

    def exit_reason_close(i: int, tr: _Trade) -> str | None:
        c = sclose[i]
        if p.hard_stop_pct and c <= tr.entry_px * (1 - p.hard_stop_pct / 100):
            return f"硬止损-{p.hard_stop_pct:.0f}%"
        rule = p.exit_rule
        if rule == "never":
            return None
        if rule == "target":
            return f"止盈+{p.target_pct:.0f}%" if c >= tr.entry_px * (1 + p.target_pct / 100) else None
        if rule == "trail":
            return (
                f"移动止损-{p.trail_pct:.0f}%" if p.trail_pct and c <= tr.peak_close * (1 - p.trail_pct / 100) else None
            )
        if rule == "time":
            return f"时间止损>{p.max_hold}日" if p.max_hold and i - tr.entry_i >= p.max_hold else None
        if rule == "ma_cross_up":
            return f"回穿MA{p.exit_ma}" if (i > 0 and below_x[i - 1] and not below_x[i]) else None
        return None

    def exit_levels(i: int, tr: _Trade) -> dict[str, float]:
        """intraday 挂单价位(用 ≤i 数据确定, 次日生效)。"""
        lv: dict[str, float] = {}
        bear, bull = [], []
        if p.hard_stop_pct:
            bear.append(tr.entry_px * (1 - p.hard_stop_pct / 100))
        if p.exit_rule == "trail" and p.trail_pct:
            bear.append(tr.peak_close * (1 - p.trail_pct / 100))
        if p.exit_rule == "target":
            bull.append(tr.entry_px * (1 + p.target_pct / 100))
        if bear:
            lv["bear"] = max(bear)  # 止损侧取最高触发价(最先被触及)
        if bull:
            lv["bull"] = min(bull)  # 止盈侧取最低触发价
        return lv

    def do_buy(i: int, price: float, sig_date: str) -> None:
        nonlocal cash, shares, cur
        shares = cash / (price * (1 + p.cost))
        cash = 0.0
        cur = _Trade(
            entry_i=i,
            entry_date=disp[i]["date"],
            entry_px=price,
            entry_raw=raw_of(i, price),
            signal_date=sig_date,
            peak_close=price,
            trough_close=price,
        )
        res.trades.append(cur)

    def do_sell(i: int, price: float, reason: str) -> None:
        nonlocal cash, shares, cur, last_exit_i
        if cur is None:
            return
        cash = shares * price * (1 - p.cost)
        shares = 0.0
        cur.exit_i, cur.exit_date, cur.exit_px = i, disp[i]["date"], price
        cur.exit_raw = raw_of(i, price)
        cur.reason = reason
        last_exit_i = i
        cur = None

    def exec_price(i: int, timing: str) -> float:
        t = "next_open" if timing == "intraday" else timing
        return {"next_open": disp[i]["open"], "next_close": disp[i]["close"], "same_close": disp[i]["close"]}[t]

    def raw_of(i: int, tr_price: float) -> float:
        """同一成交时点的原始价(展示用): disp = raw × disp_factor ⇒ raw = disp / factor。"""
        f = disp[i].get("factor") or 1.0
        return tr_price / f if f else tr_price

    for i in range(first, n):
        b = disp[i]
        # --- A. 执行前一交易日收盘后决定的挂单(信息集 ≤ i-1) ---
        if pending == "buy" and cur is None:
            do_buy(i, exec_price(i, p.entry_timing), disp[i - 1]["date"])
        elif pending == "sell" and cur is not None:
            do_sell(i, exec_price(i, p.exit_timing), pending_reason)
        elif levels and cur is not None:
            bear, bull = levels.get("bear"), levels.get("bull")
            hit, why = None, ""
            if bear is not None and b["low"] <= bear:
                hit, why = (b["open"], "跳空止损") if b["open"] <= bear else (bear, "盘中止损")
            elif bull is not None and b["high"] >= bull:
                hit, why = (b["open"], "跳空止盈") if b["open"] >= bull else (bull, "盘中止盈")
            if hit is not None:
                do_sell(i, hit, why)
        pending, pending_reason, levels = None, "", {}

        if cur is not None:
            cur.peak_close = max(cur.peak_close, b["close"])
            cur.trough_close = min(cur.trough_close, b["close"])

        # --- B. 收盘后评估信号(仅用 ≤i 数据) ---
        if cur is None:
            if entry_cond(i):
                if p.entry_timing == "same_close":
                    do_buy(i, b["close"], b["date"])
                else:
                    pending = "buy"
        elif i > cur.entry_i:  # T+1
            use_intraday = p.exit_timing == "intraday" and (
                p.exit_rule == "target" or p.exit_rule == "trail" or p.hard_stop_pct
            )
            if use_intraday:
                levels = exit_levels(i, cur)
            else:
                reason = exit_reason_close(i, cur)
                if reason:
                    if p.exit_timing == "same_close":
                        do_sell(i, b["close"], reason)
                    else:
                        pending, pending_reason = "sell", reason

        # --- C. 逐日净值 ---
        res.equity.append(cash + shares * b["close"])
        res.dates.append(b["date"])
        res.in_pos.append(shares > 0)
        cash *= 1 + cash_daily

    if cur is not None and shares > 0:
        do_sell(n - 1, disp[n - 1]["close"], "数据末端强平")
        res.equity[-1] = cash
        res.in_pos[-1] = False

    p0 = disp[first]["open"] * (1 + p.cost)
    res.bh_curve = [b["close"] / p0 for b in disp[first:]]
    return res


def matrix(
    bars_by_code: dict[str, list[dict]], codes: list[str], mas: list[int], targets: list[float], base: Params
) -> list[dict]:
    """多标的 × 多参数矩阵(用于回撤/收益对比表)。"""
    out = []
    for code in codes:
        bars = bars_by_code.get(code)
        if not bars:
            continue
        for ma in mas:
            for tg in targets:
                p = Params(**{**base.__dict__, "ma": ma, "target_pct": tg, "exit_rule": "target"})
                r = run_backtest(bars, p)
                if not r.equity:
                    continue
                m = _curve_metrics(r.equity, r.dates)
                bm = _curve_metrics(r.bh_curve, r.dates)
                closed = [t for t in r.trades if t.exit_i >= 0]
                out.append(
                    {
                        "code": code,
                        "ma": ma,
                        "target_pct": tg,
                        "n_trades": len(closed),
                        "win_rate": sum(1 for t in closed if t.exit_px > t.entry_px) / len(closed) if closed else 0.0,
                        "total_ret": m["total_ret"],
                        "cagr": m["cagr"],
                        "mdd": m["mdd"],
                        "calmar": m["calmar"],
                        "sharpe": m["sharpe"],
                        "longest_underwater_years": m["longest_underwater_years"],
                        "worst_trough": min((t.trough_close / t.entry_px - 1 for t in closed), default=0.0),
                        "max_lock_years": max(
                            (_cal_days(t.entry_date, t.exit_date) / 365.25 for t in closed), default=0.0
                        ),
                        "exposure": sum(1 for x in r.in_pos if x) / len(r.in_pos),
                        "bh_cagr": bm.get("cagr", 0.0),
                        "bh_mdd": bm.get("mdd", 0.0),
                        "bh_sharpe": bm.get("sharpe", 0.0),
                        "excess_cagr": m["cagr"] - bm.get("cagr", 0.0),
                        "window": m["window"],
                    }
                )
    return out


__all__ = [
    "EXIT_RULES",
    "TIMINGS",
    "Params",
    "_mdd_info",
    "build_response",
    "ma_series",
    "matrix",
    "run_backtest",
    "to_qfq",
]
