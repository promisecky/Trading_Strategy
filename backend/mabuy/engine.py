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

from dataclasses import dataclass, field
from datetime import date as _date

from mabuy.config import RF, TRADING_DAYS_PER_YEAR

EXIT_RULES = ("target", "ma_cross_up", "trail", "time", "never")
TIMINGS = ("next_open", "same_close", "next_close", "intraday")


@dataclass
class Params:
    ma: int = 250
    exit_rule: str = "target"
    target_pct: float = 10.0        # 止盈百分比(正数, 如 10 表示 +10%)
    hard_stop_pct: float | None = None   # 硬止损百分比(风控叠加层, 对所有出场规则生效)
    trail_pct: float | None = None       # 移动止损: 自持仓期最高收盘回撤百分比
    max_hold: int | None = None          # 时间止损(交易日)
    exit_ma: int = 250                   # ma_cross_up 用的出场均线
    cost: float = 0.0003                 # 单边成本
    cash_rate: float = 0.0               # 空仓现金年化
    signal: str = "tr"                   # tr(全收益/前复权) | raw(不复权看图)
    entry_buffer_pct: float = 0.0        # 需跌破 MA×(1-buffer) 才触发
    entry_timing: str = "next_open"
    exit_timing: str = "next_open"
    start: str | None = None
    end: str | None = None

    def validate(self) -> None:
        if self.exit_rule not in EXIT_RULES:
            raise ValueError(f"exit_rule 必须是 {EXIT_RULES} 之一, 收到 {self.exit_rule!r}")
        if self.entry_timing not in TIMINGS or self.exit_timing not in TIMINGS:
            raise ValueError(f"成交时点必须是 {TIMINGS} 之一")
        if self.signal not in ("tr", "raw"):
            raise ValueError("signal 必须是 tr 或 raw")
        if self.ma < 5:
            raise ValueError("均线窗口至少 5 日")
        if self.target_pct is not None and self.target_pct <= 0:
            raise ValueError("止盈必须为正百分比")


def _cal_days(d0: str, d1: str) -> int:
    return (_date.fromisoformat(d1) - _date.fromisoformat(d0)).days


def ma_series(closes: list[float], n: int) -> list[float | None]:
    """滚动均线: ma[t] = mean(closes[t-n+1..t]); 不足 n 根为 None(暖机期不出信号)。"""
    out: list[float | None] = [None] * len(closes)
    if n <= 0 or len(closes) < n:
        return out
    s = sum(closes[:n])
    out[n - 1] = s / n
    for i in range(n, len(closes)):
        s += closes[i] - closes[i - n]
        out[i] = s / n
    return out


def to_qfq(bars: list[dict]) -> list[dict]:
    """TR → 等比前复权(锚定末日因子), 使展示价与今日市场价可比。

    qfq = TR / factor_last; 因 factor_last 为常数, 日收益率与 MA 交叉信号不变。
    指数(factor 恒为 1)原样返回。
    """
    if not bars:
        return []
    f_last = bars[-1].get("factor") or 1.0
    if abs(f_last - 1.0) < 1e-12:
        return [dict(b) for b in bars]
    out = []
    for b in bars:
        c = dict(b)
        for k in ("open", "high", "low", "close"):
            if c.get(k) is not None:
                c[k] = c[k] / f_last
        c["factor"] = (b.get("factor") or 1.0) / f_last
        out.append(c)
    return out


@dataclass
class _Trade:
    entry_i: int
    entry_date: str
    entry_px: float
    entry_raw: float
    signal_date: str
    exit_i: int = -1
    exit_date: str = ""
    exit_px: float = 0.0
    exit_raw: float = 0.0
    reason: str = ""
    peak_close: float = 0.0
    trough_close: float = 0.0


@dataclass
class _Result:
    p: Params
    trades: list[_Trade] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    in_pos: list[bool] = field(default_factory=list)
    bars: list[dict] = field(default_factory=list)
    ma: list[float | None] = field(default_factory=list)
    first_i: int = -1
    bh_curve: list[float] = field(default_factory=list)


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
        return {"mdd": 0.0, "peak_date": "", "trough_date": "", "recover_date": "",
                "mdd_years": 0.0, "longest_underwater_years": 0.0, "underwater_pct": 0.0}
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
    below = [ma[i] is not None and sclose[i] < ma[i] * (1 - buf) for i in range(n)]
    below_x = [ma_ex[i] is not None and sclose[i] < ma_ex[i] for i in range(n)]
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
    last_exit_i = -10**9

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
            return f"移动止损-{p.trail_pct:.0f}%" if p.trail_pct and c <= tr.peak_close * (1 - p.trail_pct / 100) else None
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
            lv["bear"] = max(bear)   # 止损侧取最高触发价(最先被触及)
        if bull:
            lv["bull"] = min(bull)   # 止盈侧取最低触发价
        return lv

    def do_buy(i: int, price: float, sig_date: str) -> None:
        nonlocal cash, shares, cur
        shares = cash / (price * (1 + p.cost))
        cash = 0.0
        cur = _Trade(entry_i=i, entry_date=disp[i]["date"], entry_px=price,
                     entry_raw=raw_of(i, price), signal_date=sig_date,
                     peak_close=price, trough_close=price)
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
            use_intraday = p.exit_timing == "intraday" and (p.exit_rule == "target" or p.exit_rule == "trail" or p.hard_stop_pct)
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
        trades.append({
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
        })

    r4 = lambda x: None if x is None else round(x, 4)
    return {
        "ready": True,
        "params": {
            "ma": p.ma, "exit_rule": p.exit_rule, "target_pct": p.target_pct,
            "hard_stop_pct": p.hard_stop_pct, "trail_pct": p.trail_pct, "max_hold": p.max_hold,
            "exit_ma": p.exit_ma, "cost": p.cost, "cash_rate": p.cash_rate, "signal": p.signal,
            "entry_buffer_pct": p.entry_buffer_pct, "entry_timing": p.entry_timing,
            "exit_timing": p.exit_timing, "start": p.start, "end": p.end,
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


def matrix(bars_by_code: dict[str, list[dict]], codes: list[str], mas: list[int],
           targets: list[float], base: Params) -> list[dict]:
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
                out.append({
                    "code": code, "ma": ma, "target_pct": tg,
                    "n_trades": len(closed),
                    "win_rate": sum(1 for t in closed if t.exit_px > t.entry_px) / len(closed) if closed else 0.0,
                    "total_ret": m["total_ret"], "cagr": m["cagr"], "mdd": m["mdd"],
                    "calmar": m["calmar"], "sharpe": m["sharpe"],
                    "longest_underwater_years": m["longest_underwater_years"],
                    "worst_trough": min((t.trough_close / t.entry_px - 1 for t in closed), default=0.0),
                    "max_lock_years": max((_cal_days(t.entry_date, t.exit_date) / 365.25 for t in closed), default=0.0),
                    "exposure": sum(1 for x in r.in_pos if x) / len(r.in_pos),
                    "bh_cagr": bm.get("cagr", 0.0), "bh_mdd": bm.get("mdd", 0.0), "bh_sharpe": bm.get("sharpe", 0.0),
                    "excess_cagr": m["cagr"] - bm.get("cagr", 0.0),
                    "window": m["window"],
                })
    return out
