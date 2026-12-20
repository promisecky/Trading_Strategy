from __future__ import annotations

import statistics as st
import unicodedata

from _tmp_ma250_backtest import Result, load_canon, ma_series

CANON = load_canon()
# 主测试床: 510720 的同源指数(全收益) + 实盘标的本身
MAIN = "H00151"
LIVE = "510720"
TRACK_DIFF_PP = {"510720": -1.37, "510880": -0.85, "510300": -0.58}  # 年化跟踪差(pp), 实测值


def bars_of(tag: str) -> list[dict]:
    return CANON[tag]["bars"]


def name_of(tag: str) -> str:
    return CANON[tag]["name"]


# ---------------------------------------------------------------- 表格工具
def _dw(s: str) -> int:
    """显示宽度: 中文/全角算 2 列。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _lj(s: str, n: int) -> str:
    return s + " " * max(0, n - _dw(s))


def _rj(s: str, n: int) -> str:
    return " " * max(0, n - _dw(s)) + s


COLS = [
    ("配置", 34),
    ("笔数", 5),
    ("胜率", 6),
    ("盈亏比", 7),
    ("持仓d", 6),
    ("总收益", 9),
    ("CAGR", 8),
    ("MDD", 8),
    ("Sharpe", 7),
    ("暴露", 6),
    ("超额CAGR", 10),
]


def header() -> str:
    return "".join(_lj(h, w) if i == 0 else _rj(h, w) for i, (h, w) in enumerate(COLS))


def row(label: str, m: dict) -> str:
    if not m:
        return _lj(label, 34) + "(无交易/数据不足)"
    pf = m["profit_factor"]
    vals = [
        _lj(label, 34),
        _rj(str(m["n_trades"]), 5),
        _rj(f"{m['win_rate'] * 100:.0f}%", 6),
        _rj("inf" if pf == float("inf") else f"{pf:.2f}", 7),
        _rj(f"{m['avg_hold_days']:.0f}", 6),
        _rj(f"{m['total_ret'] * 100:+.1f}%", 9),
        _rj(f"{m['cagr'] * 100:+.2f}%", 8),
        _rj(f"{m['mdd'] * 100:.1f}%", 8),
        _rj(f"{m['sharpe']:.2f}", 7),
        _rj(f"{m['exposure'] * 100:.0f}%", 6),
        _rj(f"{m['excess_cagr'] * 100:+.2f}pp", 10),
    ]
    return "".join(vals)


def sec(title: str) -> None:
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")


def bh_metrics(r: Result) -> dict:
    """把基准曲线包装成与策略同口径的指标字典, 方便同表对比。"""
    if not r.bh_curve:
        return {}
    tmp = Result(
        cfg=r.cfg,
        tag=r.tag,
        equity=list(r.bh_curve),
        dates=list(r.bh_dates),
        in_pos=[True] * len(r.bh_curve),
        first_signal_i=r.first_signal_i,
    )
    m = tmp.metrics()
    m.update(
        {
            "n_trades": 0,
            "exposure": 1.0,
            "profit_factor": 0.0,
            "win_rate": 0.0,
            "avg_hold_days": 0,
            "excess_cagr": 0.0,
            "excess_ret": 0.0,
        }
    )
    return m


def bh_row(r: Result, label: str = "【基准】买入持有(同窗口)") -> str:
    return row(label, bh_metrics(r))


# ---------------------------------------------------------------- P1 事件研究
def event_study(tag: str, N: int = 250, min_gap: int = 60, horizons=(5, 20, 60, 120, 250)) -> None:
    bars = bars_of(tag)
    closes = [b["close"] for b in bars]
    n = len(bars)
    ma = ma_series(closes, N)
    ev, last = [], -(10**9)
    for i in range(N, n - 1):
        if ma[i] is None or ma[i - 1] is None:
            continue
        if closes[i] < ma[i] and closes[i - 1] >= ma[i - 1] and i - last >= min_gap:
            ev.append(i)
            last = i

    def fwd(i: int) -> dict:
        """从 i+1 开盘买入(实盘可执行)后的前瞻统计。"""
        e = bars[i + 1]["open"]
        end = min(i + 1 + max(horizons), n - 1)
        out = {"depth": closes[i] / ma[i] - 1, "date": bars[i]["date"], "entry": bars[i + 1]["date"], "e_px": e}
        for h in horizons:
            j = i + 1 + h
            out[f"r{h}"] = closes[j] / e - 1 if j < n else None
        seg = closes[i + 1 : end + 1]
        out["maxgain"] = max(seg) / e - 1 if seg else None
        out["maxdd"] = min(seg) / e - 1 if seg else None
        out["d2first5"] = next((k for k, c in enumerate(seg) if c >= e * 1.05), None)
        out["d2first10"] = next((k for k, c in enumerate(seg) if c >= e * 1.10), None)
        return out

    E = [fwd(i) for i in ev]
    # 无条件基准: 同期任意交易日买入(同样 i+1 开盘入场)
    ALL = [fwd(i) for i in range(N, n - 1 - max(horizons), 5)]  # 每 5 日抽样, 降低自相关影响

    def summ(rows: list[dict], key: str) -> str:
        v = [r[key] for r in rows if r.get(key) is not None]
        if not v:
            return "n/a"
        mu = sum(v) / len(v)
        sd = st.pstdev(v) if len(v) > 1 else 0
        win = sum(1 for x in v if x > 0) / len(v)
        t = mu / (sd / len(v) ** 0.5) if sd else 0
        return f"均值{mu * 100:+7.2f}% 中位{st.median(v) * 100:+7.2f}% 胜率{win * 100:3.0f}% t={t:+5.2f} n={len(v)}"

    print(
        f"\n【{tag} {name_of(tag)}】 MA{N} 跌破事件 {len(E)} 个 (间隔≥{min_gap}交易日去重), {bars[N]['date']}~{bars[-1]['date']}"
    )
    print(
        f"  期间低于年线的天数占比: {sum(1 for i in range(N, n) if ma[i] and closes[i] < ma[i]) / (n - N) * 100:.1f}%"
    )
    for h in horizons:
        print(f"  T+{h:<4} 事件后: {summ(E, f'r{h}')}")
        print(f"        无条件: {summ(ALL, f'r{h}')}")
    print(f"  250日内最大浮盈: {summ(E, 'maxgain')}")
    print(f"  250日内最大浮亏: {summ(E, 'maxdd')}")
    d5 = [r["d2first5"] for r in E if r["d2first5"] is not None]
    d10 = [r["d2first10"] for r in E if r["d2first10"] is not None]
    print(
        f"  首次达到 +5% 的交易日: {len(d5)}/{len(E)} 次达成"
        + (f", 中位 {st.median(d5):.0f} 日" if d5 else "")
        + f" | 首次 +10%: {len(d10)}/{len(E)} 次"
        + (f", 中位 {st.median(d10):.0f} 日" if d10 else "")
    )
    # 按跌破深度分层
    print("  按入场时跌破年线深度分层(250日前瞻收益均值/胜率/样本):")
    buckets = [
        (-99, -0.20, "跌破>20%"),
        (-0.20, -0.10, "跌破10~20%"),
        (-0.10, -0.05, "跌破5~10%"),
        (-0.05, -0.02, "跌破2~5%"),
        (-0.02, 0.0, "跌破0~2%"),
    ]
    for lo, hi, lab in buckets:
        sub = [r for r in E if lo <= r["depth"] < hi]
        if not sub:
            continue
        v = [r["r250"] for r in sub if r.get("r250") is not None]
        v60 = [r["r60"] for r in sub if r.get("r60") is not None]
        if not v:
            continue
        print(
            f"    {lab:<12} n={len(sub):<3} r60均值={sum(v60) / len(v60) * 100:+6.2f}% "
            f"r250均值={sum(v) / len(v) * 100:+7.2f}% 胜率={sum(1 for x in v if x > 0) / len(v) * 100:3.0f}%"
        )
    # 逐事件明细(样本少时全列)
    if len(E) <= 24:
        print("  逐事件明细:")
        for r in E:
            print(
                f"    信号{r['date']} 入场{r['entry']} 深度{r['depth'] * 100:+6.2f}% | "
                + " ".join(f"T+{h}={r[f'r{h}'] * 100:+6.1f}%" for h in (20, 60, 250) if r.get(f"r{h}") is not None)
                + f" | 峰值{r['maxgain'] * 100:+6.1f}% 谷值{r['maxdd'] * 100:+6.1f}%"
            )


# ---------------------------------------------------------------- P2 卖点动物园
