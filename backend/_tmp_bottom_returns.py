from __future__ import annotations

from _tmp_bottom_events import IDLE_YIELD, TRADING_DAYS_PER_YEAR


def fwd_stats(dates, eq, bond, below, sig_i, horizons=(20, 60, 120, 250, 500)):
    """单个事件的前瞻统计(以信号日收盘为基准, 未扣成本)。"""
    out = {}
    e0 = eq[sig_i]
    for h in horizons:
        k = sig_i + h
        out[f"f{h}"] = (eq[k] / e0 - 1) * 100 if k < len(eq) else None
    # 250 日内最大回撤(从信号日)
    peak, mdd = e0, 0.0
    for k in range(sig_i, min(sig_i + 250, len(eq))):
        peak = max(peak, eq[k])
        mdd = min(mdd, eq[k] / peak - 1)
    out["mdd250"] = mdd * 100
    # 恢复至债线上方所需交易日
    rec = None
    for k in range(sig_i + 1, len(eq)):
        if not below[k]:
            rec = k - sig_i
            break
    out["days_above"] = rec
    # 同期债基前瞻收益(250)
    k = sig_i + 250
    out["bond_f250"] = (bond[k] / bond[sig_i] - 1) * 100 if k < len(bond) else None
    return out


def run_portfolio(
    dates,
    eq,
    bond,
    below,
    events,
    rule: str,
    lag: int = 1,
    start: str | None = None,
    alloc: float = 1 / 3,
    above_run: list[int] | None = None,
    gap: int = 20,
    idle: str = "cash",
):
    """组合回测: 每事件投入当前权益的 alloc(上限可用现金)。
    idle="cash": 空仓现金吃 IDLE_YIELD; idle="bond": 底仓二级债基(吃债线日收益)。
    rule: HOLD250 / HOLD500 / EXIT_ABOVE / EXIT_EPISODE / TARGET30。
    返回 (metrics, trades, equity_curve)。"""
    n = len(dates)
    idx0 = 0
    if start:
        idx0 = next(i for i, d in enumerate(dates) if d >= start)
    cash = 1.0
    positions: list[dict] = []  # {units, entry, sig_i, entry_i}
    trades: list[dict] = []
    curve = []
    daily_r = IDLE_YIELD / TRADING_DAYS_PER_YEAR

    def equity_at(i):
        return cash + sum(p["units"] * eq[i] for p in positions)

    pending = []  # (entry_i, sig_i)
    for si in events:
        ei = si + lag
        if ei < n:
            pending.append((ei, si))
    pending.sort()
    pending = [p for p in pending if p[0] >= idx0]

    for i in range(idx0, n):
        # 1) 先结算当日到期的卖出(收盘价成交)
        keep = []
        for p in positions:
            sell_i = None
            if (
                rule == "HOLD250"
                and i >= p["entry_i"] + 250
                or rule == "HOLD500"
                and i >= p["entry_i"] + 500
                or rule == "EXIT_ABOVE"
                and i > p["entry_i"]
                and not below[i]
                or (rule == "EXIT_EPISODE" and above_run is not None and i > p["entry_i"] and above_run[i] >= gap)
                or rule == "TARGET30"
                and eq[i] >= p["entry"] * 1.3
                or rule == "TARGET30"
                and i >= p["entry_i"] + 500
            ):
                sell_i = i
            if sell_i is not None:
                cash += p["units"] * eq[i]
                trades.append({**p, "sell_date": dates[i], "sell": eq[i], "ret_pct": (eq[i] / p["entry"] - 1) * 100})
            else:
                keep.append(p)
        positions = keep
        # 2) 当日入场(信号日+lag 收盘成交)
        while pending and pending[0][0] == i:
            ei, si = pending.pop(0)
            eqv = equity_at(i)
            invest = min(eqv * alloc, cash)
            if invest > 1e-9:
                units = invest / eq[i]
                cash -= invest
                positions.append(
                    {
                        "units": units,
                        "entry": eq[i],
                        "sig_i": si,
                        "entry_i": i,
                        "sig_date": dates[si],
                        "entry_date": dates[i],
                    }
                )
        # 3) 闲置资金计息(现金或债基底仓) + 记录
        cash *= (bond[i] / bond[i - 1]) if (idle == "bond" and i > 0) else (1 + daily_r)
        curve.append((dates[i], equity_at(i)))
    # 期末未平仓按最后收盘计浮盈
    final = curve[-1][1] if curve else 1.0
    yrs = (len(curve) / TRADING_DAYS_PER_YEAR) if curve else 1.0
    total = final - 1
    cagr = (final ** (1 / yrs) - 1) * 100 if yrs > 0 and final > 0 else 0.0
    rets = []
    for k in range(1, len(curve)):
        rets.append(curve[k][1] / curve[k - 1][1] - 1)
    import statistics as st

    vol = st.pstdev(rets) * (TRADING_DAYS_PER_YEAR**0.5) * 100 if rets else 0.0
    sharpe = (
        ((sum(rets) / len(rets) - daily_r) / st.pstdev(rets) * (TRADING_DAYS_PER_YEAR**0.5))
        if rets and st.pstdev(rets) > 0
        else 0.0
    )
    peak, mdd = curve[0][1], 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    closed = [t for t in trades if "ret_pct" in t]
    wins = sum(1 for t in closed if t["ret_pct"] > 0)
    metrics = {
        "total_pct": total * 100,
        "cagr_pct": cagr,
        "vol_pct": vol,
        "sharpe": sharpe,
        "maxdd_pct": mdd * 100,
        "calmar": cagr / abs(mdd * 100) if mdd < 0 else 0.0,
        "rounds": len(closed),
        "win_pct": wins / len(closed) * 100 if closed else 0.0,
        "open": len(positions),
    }
    return metrics, trades, curve


def bh_metrics(dates, series, start: str) -> dict:
    idx0 = next(i for i, d in enumerate(dates) if d >= start)
    v = series[-1] / series[idx0]
    yrs = (len(dates) - idx0) / TRADING_DAYS_PER_YEAR
    rets = [series[k] / series[k - 1] - 1 for k in range(idx0 + 1, len(series))]
    import statistics as st

    peak, mdd = series[idx0], 0.0
    for k in range(idx0, len(series)):
        peak = max(peak, series[k])
        mdd = min(mdd, series[k] / peak - 1)
    return {
        "total_pct": (v - 1) * 100,
        "cagr_pct": (v ** (1 / yrs) - 1) * 100,
        "vol_pct": st.pstdev(rets) * (TRADING_DAYS_PER_YEAR**0.5) * 100,
        "sharpe": (st.mean(rets) / st.pstdev(rets)) * (TRADING_DAYS_PER_YEAR**0.5) if st.pstdev(rets) > 0 else 0,
        "maxdd_pct": mdd * 100,
    }


def show_m(tag: str, m: dict) -> None:
    print(
        f"  {tag:<26} 累计{m['total_pct']:>8.1f}% 年化{m['cagr_pct']:>6.2f}% 波动{m.get('vol_pct', 0):>6.2f}% "
        f"夏普{m['sharpe']:>5.2f} 回撤{m['maxdd_pct']:>7.2f}% 卡玛{m.get('calmar', 0):>5.2f} "
        f"往返{m.get('rounds', '-'):>3} 胜率{m.get('win_pct', 0):>5.1f}%"
    )
