from __future__ import annotations

from _tmp_ma250_model import LEVEL_RULES, TRADING_DAYS, Cfg, Result, Trade, align_signal, ma_series


def run(tag: str, bars_all: list[dict], cfg: Cfg) -> Result:
    bars = bars_all
    if cfg.start:
        bars = [b for b in bars if b["date"] >= cfg.start]
    if cfg.end:
        bars = [b for b in bars if b["date"] <= cfg.end]
    n = len(bars)
    res = Result(cfg=cfg, tag=tag, n=n, bars=bars)
    N = cfg.ma_window
    if n < N + 5:
        return res

    def sig(i: int, key: str = "close") -> float:
        """信号口径价格: tr(默认, 全收益) 或 raw(原始价, 即"看图不复权"口径)。"""
        return bars[i]["raw_close"] if cfg.signal_on == "raw" else bars[i][key]

    sclose = [sig(i) for i in range(n)]
    if cfg.signal_from:
        ext = align_signal(bars, cfg.signal_from)
        if ext is None:
            raise ValueError(f"signal_from={cfg.signal_from} 无法对齐到 {tag} 的交易日")
        sclose = ext
    ma = ma_series(sclose, N)
    need_ex = cfg.exit_rule in ("ma_cross_up", "ma_cross_down", "dev") or cfg.slope_exit
    ma_ex = ma_series(sclose, cfg.exit_ma) if need_ex else ma
    below = [mean is not None and sclose[i] < mean * (1 - cfg.entry_buffer) for i, mean in enumerate(ma)]
    below_x = [mean is not None and sclose[i] < mean for i, mean in enumerate(ma_ex)]

    first = N
    if need_ex:
        first = max(first, cfg.exit_ma)
    while first < n and (ma[first] is None or (need_ex and ma_ex[first] is None)):
        first += 1
    res.first_signal_i = first
    if first >= n - 1:
        return res

    cash_daily = (1 + cfg.cash_rate) ** (1 / TRADING_DAYS) - 1
    cash, shares = 1.0 - cfg.core_weight, 0.0
    # 核心底仓: 在首个可交易日开盘买入, 全程不动(含买入成本)
    core_shares = cfg.core_weight / (bars[first]["open"] * (1 + cfg.cost)) if cfg.core_weight > 0 else 0.0
    pending: str | None = None
    pending_reason = ""
    levels: dict[str, float] = {}
    cur: Trade | None = None
    last_exit_i = -(10**9)

    def entry_cond(i: int) -> bool:
        if i <= first or ma[i] is None or ma[i - 1] is None:
            return False
        if cfg.gate_map is not None and cfg.gate_max is not None:
            g = cfg.gate_map.get(bars[i]["date"])
            if g is None or g > cfg.gate_max:
                return False
        if cfg.mirror:
            p = ma_ex[i] is not None and ma_ex[i - 1] is not None
            return bool(p and (not below_x[i]) and below_x[i - 1])
        return bool(below[i] and not below[i - 1])

    def exit_close_reason(i: int, tr: Trade) -> str | None:
        """收盘信号型出场(仅用 ≤i 数据)。"""
        c = sclose[i]
        current, previous = ma_ex[i], ma_ex[i - 1]
        rule = cfg.exit_rule
        # 硬止损风控层: 先于任何规则判定
        if cfg.hard_stop and c <= tr.entry_px * (1 - cfg.hard_stop):
            return f"hard_stop{-cfg.hard_stop * 100:.0f}%"
        if rule == "never":
            return None
        if rule == "time":
            return f"time>{cfg.max_hold}d" if cfg.max_hold and i - tr.entry_i >= cfg.max_hold else None
        if rule == "ma_cross_down":
            # 镜像策略专用: 跌破出场均线即清仓(经典年线趋势择时)
            if i > 0 and (not below_x[i - 1]) and below_x[i]:
                return f"cross_down_MA{cfg.exit_ma}"
            return None
        if rule == "ma_cross_up":
            if i > 0 and below_x[i - 1] and not below_x[i]:
                return f"cross_up_MA{cfg.exit_ma}"
            if cfg.slope_exit and current is not None and previous is not None and current < previous:
                return f"MA{cfg.exit_ma}拐头"
            return None
        if rule == "dev":
            if current is not None and cfg.dev_k is not None and c >= current * (1 + cfg.dev_k):
                return f"偏离MA{cfg.exit_ma}≥{cfg.dev_k * 100:.0f}%"
            if cfg.slope_exit and current is not None and previous is not None and current < previous:
                return f"MA{cfg.exit_ma}拐头"
            return None
        if rule in LEVEL_RULES:
            if cfg.stop and c <= tr.entry_px * (1 - cfg.stop):
                return f"stop{-cfg.stop * 100:.0f}%"
            if cfg.trail and c <= tr.peak_close * (1 - cfg.trail):
                return f"trail{-cfg.trail * 100:.0f}%"
            if cfg.chandelier and c <= tr.peak_high * (1 - cfg.chandelier):
                return f"chand{-cfg.chandelier * 100:.0f}%"
            if cfg.target and c >= tr.entry_px * (1 + cfg.target):
                return f"target+{cfg.target * 100:.0f}%"
            if rule == "combo" and cfg.max_hold and i - tr.entry_i >= cfg.max_hold:
                return f"time>{cfg.max_hold}d"
            return None
        return None

    def exit_levels(i: int, tr: Trade) -> dict[str, float]:
        """intraday 挂单价位(用 ≤i 数据确定, 次日生效)。bear=止损侧, bull=止盈侧。

        止损侧取"最高"的触发价(最先被触及), 止盈侧取"最低"的触发价;
        同日两侧都触及时由调用方按 bear 优先(保守约定)。
        """
        lv: dict[str, float] = {}
        bear = []
        if cfg.hard_stop:
            bear.append(tr.entry_px * (1 - cfg.hard_stop))
        if cfg.stop:
            bear.append(tr.entry_px * (1 - cfg.stop))
        if cfg.trail:
            bear.append(tr.peak_close * (1 - cfg.trail))
        if cfg.chandelier:
            bear.append(tr.peak_high * (1 - cfg.chandelier))
        if bear:
            lv["bear"] = max(bear)
        bull = []
        if cfg.target:
            bull.append(tr.entry_px * (1 + cfg.target))
        if cfg.dev_k is not None and cfg.exit_rule == "dev" and (exit_mean := ma_ex[i]) is not None:
            bull.append(exit_mean * (1 + cfg.dev_k))
        if bull:
            lv["bull"] = min(bull)
        return lv

    def do_buy(i: int, price: float) -> None:
        nonlocal cash, shares, cur
        shares = cash / (price * (1 + cfg.cost))
        cash = 0.0
        cur = Trade(
            entry_i=i,
            entry_date=bars[i]["date"],
            entry_px=price,
            entry_raw=bars[i]["raw_close"],
            peak_close=price,
            peak_high=bars[i]["high"],
            trough_close=price,
        )
        res.trades.append(cur)

    def do_sell(i: int, price: float, reason: str) -> None:
        nonlocal cash, shares, cur, last_exit_i
        if cur is None:
            return
        cash = shares * price * (1 - cfg.cost)
        shares = 0.0
        cur.exit_i, cur.exit_date, cur.exit_px, cur.exit_raw = i, bars[i]["date"], price, bars[i]["raw_close"]
        cur.reason = reason
        last_exit_i = i
        cur = None

    def exec_price(i: int, timing: str) -> float:
        # intraday 仅适用于价位单; 若收盘信号单落到这里, 按次日开盘成交(保守)
        t = "next_open" if timing == "intraday" else timing
        return {"next_open": bars[i]["open"], "next_close": bars[i]["close"], "same_close": bars[i]["close"]}[t]

    for i in range(first, n):
        b = bars[i]
        # --- A. 执行前一日收盘后决定的挂单(全部为 ≤i-1 信息) ---
        if pending == "buy" and cur is None:
            do_buy(i, exec_price(i, cfg.entry_timing))
        elif pending == "sell" and cur is not None:
            do_sell(i, exec_price(i, cfg.exit_timing), pending_reason)
        elif levels and cur is not None:
            bear, bull = levels.get("bear"), levels.get("bull")
            hit, why = None, ""
            if bear is not None and (b["open"] <= bear or b["low"] <= bear):
                hit, why = (min(b["open"], bear)), "bear_gap" if b["open"] <= bear else "bear"
            elif bull is not None and (b["open"] >= bull or b["high"] >= bull):
                hit, why = (max(b["open"], bull)), "bull_gap" if b["open"] >= bull else "bull"
            if hit is not None:
                do_sell(i, hit, f"{why}@{hit:.4f}")
        pending, pending_reason, levels = None, "", {}

        if cur is not None:
            cur.peak_close = max(cur.peak_close, b["close"])
            cur.peak_high = max(cur.peak_high, b["high"])
            cur.trough_close = min(cur.trough_close, b["close"])

        # --- B. 收盘后评估信号(仅用 ≤i 数据) ---
        if cur is None:
            if i - last_exit_i > cfg.reentry_cooldown and entry_cond(i):
                if cfg.entry_timing == "same_close":
                    do_buy(i, b["close"])
                else:
                    pending = "buy"
        elif i > cur.entry_i:  # T+1
            use_intraday = cfg.exit_timing == "intraday" and (cfg.exit_rule in LEVEL_RULES or bool(cfg.hard_stop))
            if use_intraday:
                levels = exit_levels(i, cur)
            else:
                reason = exit_close_reason(i, cur)
                if reason:
                    if cfg.exit_timing == "same_close":
                        do_sell(i, b["close"], reason)
                    else:
                        pending, pending_reason = "sell", reason

        # --- C. 逐日净值(现金按日计息; 含核心底仓) ---
        res.equity.append(cash + (shares + core_shares) * b["close"])
        res.dates.append(b["date"])
        res.in_pos.append(shares > 0)
        cash *= 1 + cash_daily

    if cur is not None and shares > 0:
        do_sell(n - 1, bars[n - 1]["close"], "END_OF_DATA")
        res.equity[-1] = cash + core_shares * bars[n - 1]["close"]
        res.in_pos[-1] = False

    # 基准: 同窗口买入持有(first 日开盘买入, 含单边买入成本, 期末按收盘估值)
    p0 = bars[first]["open"] * (1 + cfg.cost)
    res.bh_curve = [b["close"] / p0 for b in bars[first:]]
    res.bh_dates = [b["date"] for b in bars[first:]]
    return res
