"""寻底策略引擎: 同基归一 / 底部区检测 / 组合回测(纯函数, 不触库不触网)。

防前视口径: 信号日=确认窗口末日(收盘可知), 成交默认次收盘(ENTRY_LAG_DAYS=1);
区结束卖出=连续 GAP_DAYS 站回债基线上方之日收盘确认, 次日收盘成交(同 lag)。
"""

from __future__ import annotations

from bottom.config import (
    ALLOC_PER_ENTRY,
    CONFIRM_DAYS,
    GAP_DAYS,
    IDLE_YIELD_PCT,
    TRADING_DAYS_PER_YEAR,
)


def build_norm(
    dates: list[str], eq_raw: list[float], bond_raw: list[float], base: str
) -> tuple[list[str], list[float], list[float]]:
    """同基日归一化: 基日两线均=1。返回 base 起(含)的序列。"""
    if base in dates:
        i0 = dates.index(base)
    else:
        i0 = next(i for i, d in enumerate(dates) if d >= base)
    eb, bb = eq_raw[i0], bond_raw[i0]
    ds = dates[i0:]
    return ds, [v / eb for v in eq_raw[i0:]], [v / bb for v in bond_raw[i0:]]


def below_series(eq: list[float], bond: list[float]) -> list[bool]:
    return [e < b for e, b in zip(eq, bond)]


def above_run_series(below: list[bool]) -> list[int]:
    """截至当日连续"站回债基线上方"天数(跌破日归零)。"""
    out: list[int] = []
    run = 0
    for b in below:
        run = 0 if b else run + 1
        out.append(run)
    return out


def detect_episodes(
    below: list[bool], confirm: int = CONFIRM_DAYS, gap: int = GAP_DAYS
) -> list[tuple[int, int, list[int]]]:
    """底部区检测: below 持续 confirm 天开启一区; 区内 ≤gap 天的短暂反弹
    合并进同一区; above 连续 >gap 天区结束。
    返回 [(区首下标, 区末下标, [加仓信号下标...])]; 加仓信号=区首确认日 +
    区内每次"前日 above 当日 below"的重新跌破日(当日收盘可知)。"""
    n = len(below)
    episodes: list[tuple[int, int, list[int]]] = []
    i = 0
    while i < n:
        if not below[i]:
            i += 1
            continue
        j = i
        while j < n and below[j] and j - i < confirm:
            j += 1
        if j - i < confirm:  # 未达确认天数: 假跌破, 跳过
            i = j
            continue
        start = i
        seg_end = j - 1
        tranches = [j - 1]
        k = j
        above_run = 0
        while k < n:
            if below[k]:
                above_run = 0
                if k > 0 and not below[k - 1]:
                    tranches.append(k)
                seg_end = k
            else:
                above_run += 1
                if above_run > gap:
                    break
            k += 1
        episodes.append((start, seg_end, tranches))
        i = k + 1
    return episodes


def step_tranches(
    episodes: list[tuple[int, int, list[int]]],
    eq: list[float],
    below: list[bool],
    step_pct: float = 5.0,
) -> list[int]:
    """v2 加仓点: 区首 + 区内每较上次加仓价跌 step_pct% 的交易日(须在区内)。
    实验证明优于 v1 的每次重新跌破: 磨底区下跌也能分批, 反弹再跌破不重复加。"""
    out: list[int] = []
    for st, en, _tr in episodes:
        last_px = eq[st]
        out.append(st)
        for k in range(st + 1, en + 1):
            if below[k] and eq[k] <= last_px * (1 - step_pct / 100):
                out.append(k)
                last_px = eq[k]
    return out


def run_portfolio(
    dates: list[str],
    eq: list[float],
    bond: list[float],
    below: list[bool],
    entries: list[int],
    rule: str,
    lag: int = 1,
    start: str | None = None,
    alloc: float = ALLOC_PER_ENTRY,
    above_run: list[int] | None = None,
    gap: int = GAP_DAYS,
    idle: str = "cash",
) -> tuple[dict, list[dict], list[tuple[str, float]]]:
    """组合回测: 每个加仓信号投入当前权益的 alloc(上限可用现金)。
    rule: EXIT_EPISODE(区结束卖出, 主规则) / HOLD250 / HOLD500 / TARGET30。
    idle: "cash"=空仓吃 IDLE_YIELD_PCT; "bond"=底仓二级债基(吃债线日收益)。
    返回 (metrics, trades, equity_curve)。"""
    n = len(dates)
    idx0 = 0
    if start:
        idx0 = next((i for i, d in enumerate(dates) if d >= start), n)
    daily_r = IDLE_YIELD_PCT / 100 / TRADING_DAYS_PER_YEAR
    cash = 1.0
    positions: list[dict] = []
    trades: list[dict] = []
    curve: list[tuple[str, float]] = []

    def equity_at(i: int) -> float:
        return cash + sum(p["units"] * eq[i] for p in positions)

    pending = sorted((si + lag, si) for si in entries if si + lag < n)
    pending = [p for p in pending if p[0] >= idx0]
    pi = 0
    for i in range(idx0, n):
        keep = []
        for p in positions:
            sell = False
            if rule == "HOLD250":
                sell = i >= p["entry_i"] + 250
            elif rule == "HOLD500":
                sell = i >= p["entry_i"] + 500
            elif rule == "EXIT_EPISODE":
                sell = above_run is not None and i > p["entry_i"] and above_run[i] >= gap
            elif rule == "TARGET30":
                sell = eq[i] >= p["entry"] * 1.3 or i >= p["entry_i"] + 500
            if sell:
                cash += p["units"] * eq[i]
                trades.append(
                    {
                        "sig_date": p["sig_date"],
                        "entry_date": p["entry_date"],
                        "sell_date": dates[i],
                        "ret_pct": round((eq[i] / p["entry"] - 1) * 100, 2),
                    }
                )
            else:
                keep.append(p)
        positions = keep
        while pi < len(pending) and pending[pi][0] == i:
            _, si = pending[pi]
            pi += 1
            eqv = equity_at(i)
            invest = min(eqv * alloc, cash)
            if invest > 1e-9:
                cash -= invest
                positions.append(
                    {
                        "units": invest / eq[i],
                        "entry": eq[i],
                        "entry_i": i,
                        "sig_date": dates[si],
                        "entry_date": dates[i],
                    }
                )
        # 闲置资金计息(现金或债基底仓); 窗口首日不计(无昨收基准) + 记录
        if i > idx0:
            cash *= (bond[i] / bond[i - 1]) if idle == "bond" else (1 + daily_r)
        curve.append((dates[i], equity_at(i)))
    if not curve:
        empty = {
            "total_pct": 0.0,
            "cagr_pct": 0.0,
            "vol_pct": 0.0,
            "sharpe": 0.0,
            "maxdd_pct": 0.0,
            "calmar": 0.0,
            "rounds": 0,
            "win_pct": 0.0,
            "open": 0,
        }
        return empty, [], []
    final = curve[-1][1]
    yrs = len(curve) / TRADING_DAYS_PER_YEAR
    rets = [curve[k][1] / curve[k - 1][1] - 1 for k in range(1, len(curve))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets) if rets else 0.0
    vol_d = var**0.5
    peak, mdd = curve[0][1], 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    cagr = (final ** (1 / yrs) - 1) * 100 if yrs > 0 and final > 0 else 0.0
    closed = trades
    wins = sum(1 for t in closed if t["ret_pct"] > 0)
    metrics = {
        "total_pct": round((final - 1) * 100, 2),
        "cagr_pct": round(cagr, 2),
        "vol_pct": round(vol_d * (TRADING_DAYS_PER_YEAR**0.5) * 100, 2),
        "sharpe": round((mean - daily_r) / vol_d * (TRADING_DAYS_PER_YEAR**0.5), 2) if vol_d > 0 else 0.0,
        "maxdd_pct": round(mdd * 100, 2),
        "calmar": round(cagr / abs(mdd * 100), 2) if mdd < 0 else 0.0,
        "rounds": len(closed),
        "win_pct": round(wins / len(closed) * 100, 1) if closed else 0.0,
        "open": len(positions),
    }
    return metrics, trades, curve


def bh_metrics(dates: list[str], series: list[float], start: str) -> dict:
    """买入持有基线指标。"""
    idx0 = next((i for i, d in enumerate(dates) if d >= start), len(dates) - 1)
    sub = series[idx0:]
    v = sub[-1] / sub[0]
    yrs = (len(sub) - 1) / TRADING_DAYS_PER_YEAR
    rets = [sub[k] / sub[k - 1] - 1 for k in range(1, len(sub))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets) if rets else 0.0
    vol_d = var**0.5
    peak, mdd = sub[0], 0.0
    for x in sub:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    return {
        "total_pct": round((v - 1) * 100, 2),
        "cagr_pct": round((v ** (1 / yrs) - 1) * 100, 2) if yrs > 0 else 0.0,
        "vol_pct": round(vol_d * (TRADING_DAYS_PER_YEAR**0.5) * 100, 2),
        "sharpe": round(mean / vol_d * (TRADING_DAYS_PER_YEAR**0.5), 2) if vol_d > 0 else 0.0,
        "maxdd_pct": round(mdd * 100, 2),
        "rounds": 0,
        "win_pct": 0.0,
    }


def episode_fwd_stats(eq: list[float], bond: list[float], below: list[bool], sig_i: int) -> dict:
    """区首前瞻统计(事件研究用, 未扣成本): f250/f500/250日内最大回撤。"""
    n = len(eq)
    e0 = eq[sig_i]
    out: dict = {}
    for h in (250, 500):
        k = sig_i + h
        out[f"f{h}"] = round((eq[k] / e0 - 1) * 100, 1) if k < n else None
    peak, mdd = e0, 0.0
    for k in range(sig_i, min(sig_i + 250, n)):
        peak = max(peak, eq[k])
        mdd = min(mdd, eq[k] / peak - 1)
    out["mdd250"] = round(mdd * 100, 1)
    k = sig_i + 250
    out["bond_f250"] = round((bond[k] / bond[sig_i] - 1) * 100, 1) if k < n else None
    return out
