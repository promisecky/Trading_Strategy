"""实验专用(非生产): "跌破250日均线买入" 策略的验证与卖点寻优。

四层结构:
  P1 事件研究(第一性原理): 不看策略, 先看"跌破年线"这个事件本身有没有正期望,
     与"任意交易日买入"的无条件分布对比, 并按跌破深度分层;
  P2 卖点动物园: 在 H00151(上证国企红利全收益, 21.8年, 与 510720 同源)上系统对比
     20+ 种卖点(对称回穿/偏离度/止盈/止损/移动止损/吊灯/时间/组合);
  P3 对抗性稳健性: MA 窗口、成本、成交时点、信号口径(TR vs 原始价)、入场缓冲、
     子区间 walk-forward、镜像顺势策略对照、真实跟踪差折扣;
  P4 510720 实测 + 逐笔归因(卖后漂移/坐电梯诊断)。

用法: cd backend && ../.venv/bin/python _tmp_ma250_exp.py > /tmp/ma250/report.txt
"""

from __future__ import annotations

import statistics as st
import unicodedata
from dataclasses import replace
from datetime import date as _d, timedelta

from _tmp_ma250_backtest import Cfg, Result, load_canon, ma_series, run, self_test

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
    ("配置", 34), ("笔数", 5), ("胜率", 6), ("盈亏比", 7), ("持仓d", 6),
    ("总收益", 9), ("CAGR", 8), ("MDD", 8), ("Sharpe", 7), ("暴露", 6), ("超额CAGR", 10),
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
    tmp = Result(cfg=r.cfg, tag=r.tag, equity=list(r.bh_curve), dates=list(r.bh_dates),
                 in_pos=[True] * len(r.bh_curve), first_signal_i=r.first_signal_i)
    m = tmp.metrics()
    m.update({"n_trades": 0, "exposure": 1.0, "profit_factor": 0.0, "win_rate": 0.0,
              "avg_hold_days": 0, "excess_cagr": 0.0, "excess_ret": 0.0})
    return m


def bh_row(r: Result, label: str = "【基准】买入持有(同窗口)") -> str:
    return row(label, bh_metrics(r))


# ---------------------------------------------------------------- P1 事件研究
def event_study(tag: str, N: int = 250, min_gap: int = 60, horizons=(5, 20, 60, 120, 250)) -> None:
    bars = bars_of(tag)
    closes = [b["close"] for b in bars]
    n = len(bars)
    ma = ma_series(closes, N)
    ev, last = [], -10**9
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

    print(f"\n【{tag} {name_of(tag)}】 MA{N} 跌破事件 {len(E)} 个 (间隔≥{min_gap}交易日去重), {bars[N]['date']}~{bars[-1]['date']}")
    print(f"  期间低于年线的天数占比: {sum(1 for i in range(N, n) if ma[i] and closes[i] < ma[i]) / (n - N) * 100:.1f}%")
    for h in horizons:
        print(f"  T+{h:<4} 事件后: {summ(E, f'r{h}')}")
        print(f"        无条件: {summ(ALL, f'r{h}')}")
    print(f"  250日内最大浮盈: {summ(E, 'maxgain')}")
    print(f"  250日内最大浮亏: {summ(E, 'maxdd')}")
    d5 = [r["d2first5"] for r in E if r["d2first5"] is not None]
    d10 = [r["d2first10"] for r in E if r["d2first10"] is not None]
    print(f"  首次达到 +5% 的交易日: {len(d5)}/{len(E)} 次达成"
          + (f", 中位 {st.median(d5):.0f} 日" if d5 else "")
          + f" | 首次 +10%: {len(d10)}/{len(E)} 次" + (f", 中位 {st.median(d10):.0f} 日" if d10 else ""))
    # 按跌破深度分层
    print("  按入场时跌破年线深度分层(250日前瞻收益均值/胜率/样本):")
    buckets = [(-99, -0.20, "跌破>20%"), (-0.20, -0.10, "跌破10~20%"), (-0.10, -0.05, "跌破5~10%"), (-0.05, -0.02, "跌破2~5%"), (-0.02, 0.0, "跌破0~2%")]
    for lo, hi, lab in buckets:
        sub = [r for r in E if lo <= r["depth"] < hi]
        if not sub:
            continue
        v = [r["r250"] for r in sub if r.get("r250") is not None]
        v60 = [r["r60"] for r in sub if r.get("r60") is not None]
        if not v:
            continue
        print(f"    {lab:<12} n={len(sub):<3} r60均值={sum(v60) / len(v60) * 100:+6.2f}% "
              f"r250均值={sum(v) / len(v) * 100:+7.2f}% 胜率={sum(1 for x in v if x > 0) / len(v) * 100:3.0f}%")
    # 逐事件明细(样本少时全列)
    if len(E) <= 24:
        print("  逐事件明细:")
        for r in E:
            print(f"    信号{r['date']} 入场{r['entry']} 深度{r['depth'] * 100:+6.2f}% | "
                  + " ".join(f"T+{h}={r[f'r{h}'] * 100:+6.1f}%" for h in (20, 60, 250) if r.get(f"r{h}") is not None)
                  + f" | 峰值{r['maxgain'] * 100:+6.1f}% 谷值{r['maxdd'] * 100:+6.1f}%")


# ---------------------------------------------------------------- P2 卖点动物园
def zoo() -> list[tuple[str, Cfg]]:
    Z: list[tuple[str, Cfg]] = [
        ("01  永不卖(持有到期末)", Cfg(exit_rule="never")),
        ("02  对称:回穿MA250", Cfg(exit_rule="ma_cross_up", exit_ma=250)),
        ("03  回穿MA200", Cfg(exit_rule="ma_cross_up", exit_ma=200)),
        ("04  回穿MA120", Cfg(exit_rule="ma_cross_up", exit_ma=120)),
        ("05  回穿MA60", Cfg(exit_rule="ma_cross_up", exit_ma=60)),
        ("06  回穿MA20", Cfg(exit_rule="ma_cross_up", exit_ma=20)),
        ("07  回穿MA250或MA250拐头", Cfg(exit_rule="ma_cross_up", exit_ma=250, slope_exit=True)),
        ("08  MA250拐头即卖", Cfg(exit_rule="dev", exit_ma=250, slope_exit=True)),
        ("09  偏离MA250达+0%", Cfg(exit_rule="dev", exit_ma=250, dev_k=0.0)),
        ("10  偏离MA250达+5%", Cfg(exit_rule="dev", exit_ma=250, dev_k=0.05)),
        ("11  偏离MA250达+10%", Cfg(exit_rule="dev", exit_ma=250, dev_k=0.10)),
        ("12  偏离MA120达+5%", Cfg(exit_rule="dev", exit_ma=120, dev_k=0.05)),
        ("13  止盈+5%", Cfg(exit_rule="target", target=0.05)),
        ("14  止盈+10%", Cfg(exit_rule="target", target=0.10)),
        ("15  止盈+15%", Cfg(exit_rule="target", target=0.15)),
        ("16  止盈+20%", Cfg(exit_rule="target", target=0.20)),
        ("17  止盈+30%", Cfg(exit_rule="target", target=0.30)),
        ("18  止损-5%", Cfg(exit_rule="stop", stop=0.05)),
        ("19  止损-10%", Cfg(exit_rule="stop", stop=0.10)),
        ("20  止损-15%", Cfg(exit_rule="stop", stop=0.15)),
        ("21  移动止损5%(收盘峰)", Cfg(exit_rule="trail", trail=0.05)),
        ("22  移动止损8%", Cfg(exit_rule="trail", trail=0.08)),
        ("23  移动止损10%", Cfg(exit_rule="trail", trail=0.10)),
        ("24  移动止损15%", Cfg(exit_rule="trail", trail=0.15)),
        ("25  移动止损20%", Cfg(exit_rule="trail", trail=0.20)),
        ("26  吊灯止损10%(最高价)", Cfg(exit_rule="chandelier", chandelier=0.10)),
        ("27  吊灯止损15%", Cfg(exit_rule="chandelier", chandelier=0.15)),
        ("28  时间止损20日", Cfg(exit_rule="time", max_hold=20)),
        ("29  时间止损60日", Cfg(exit_rule="time", max_hold=60)),
        ("30  时间止损120日", Cfg(exit_rule="time", max_hold=120)),
        ("31  时间止损250日", Cfg(exit_rule="time", max_hold=250)),
        ("32  组合:止盈15%+移损10%", Cfg(exit_rule="combo", target=0.15, trail=0.10)),
        ("33  组合:止盈20%+移损12%", Cfg(exit_rule="combo", target=0.20, trail=0.12)),
        ("34  组合:回穿MA250+硬止损15%", Cfg(exit_rule="ma_cross_up", exit_ma=250, hard_stop=0.15)),
        ("35  组合:回穿MA120+硬止损15%", Cfg(exit_rule="ma_cross_up", exit_ma=120, hard_stop=0.15)),
        ("36  组合:移损10%+时间250日", Cfg(exit_rule="combo", trail=0.10, max_hold=250)),
        ("37  组合:止盈20%+时间250日", Cfg(exit_rule="combo", target=0.20, max_hold=250)),
        ("【对照】镜像:上穿MA250买/跌破卖", Cfg(mirror=True, exit_rule="ma_cross_down", exit_ma=250)),
    ]
    return Z


def run_zoo(tag: str, base_cost: float = 0.0003, start: str | None = None, end: str | None = None) -> list[tuple[str, dict, Result]]:
    bars = bars_of(tag)
    out = []
    for label, cfg in zoo():
        c = replace(cfg, cost=base_cost, start=start, end=end)
        r = run(tag, bars, c)
        out.append((label, r.metrics(), r))
    return out


def print_zoo(res: list[tuple[str, dict, Result]], title: str) -> None:
    sec(title)
    print(header())
    print("-" * 104)
    if res:
        print(bh_row(res[0][2]))
        print("-" * 104)
    for label, m, _ in res:
        print(row(label, m))


# ---------------------------------------------------------------- P3 稳健性
def sweep(tag: str, best: Cfg) -> None:
    bars = bars_of(tag)
    sec(f"P3 对抗性稳健性套件 — {tag} {name_of(tag)} (基准卖点: {_label_of(best)})")
    ref = run(tag, bars, best)

    print("\n[1] MA 窗口敏感性(买入信号均线, 其余参数不变) — 若 250 只是幸运峰则不可信")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for N in (20, 60, 120, 200, 220, 250, 280, 300):
        m = run(tag, bars, replace(best, ma_window=N)).metrics()
        print(row(f"MA{N}", m))

    print("\n[2] 出场均线窗口敏感性(仅对称回穿类有效)")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for M in (20, 60, 120, 200, 250, 300):
        m = run(tag, bars, replace(best, exit_rule="ma_cross_up", exit_ma=M)).metrics()
        print(row(f"回穿MA{M}", m))

    print("\n[3] 成本敏感性(单边; 0.03%=佣金+滑点基准, 0.3%=极端)")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for c in (0.0, 0.0001, 0.0003, 0.001, 0.003):
        m = run(tag, bars, replace(best, cost=c)).metrics()
        print(row(f"单边成本{c * 100:.2f}%", m))

    print("\n[4] 成交时点敏感性(信号在收盘后产生 → 实盘最早次日开盘)")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for et in ("same_close", "next_open", "next_close"):
        for xt in ("same_close", "next_open", "next_close"):
            m = run(tag, bars, replace(best, entry_timing=et, exit_timing=xt)).metrics()
            print(row(f"入{et}/出{xt}", m))
    m = run(tag, bars, replace(best, exit_timing="intraday")).metrics()
    print(row("出场改盘中挂单(intraday)", m))

    print("\n[5] 信号口径: 全收益(TR, 等价软件前复权) vs 原始价(raw, 不复权看图)")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for s in ("tr", "raw"):
        m = run(tag, bars, replace(best, signal_on=s)).metrics()
        print(row(f"signal_on={s}", m))

    print("\n[6] 入场缓冲(需跌破 MA×(1-buffer) 才买, 过滤贴线噪声)")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for bf in (0.0, 0.01, 0.02, 0.03, 0.05):
        m = run(tag, bars, replace(best, entry_buffer=bf)).metrics()
        print(row(f"buffer={bf * 100:.0f}%", m))

    print("\n[7] 空仓现金收益(货基 1.5%/年)与再入场冷却")
    print(header()); print(bh_row(ref)); print("-" * 104)
    for cr in (0.0, 0.015):
        for cd in (0, 20):
            m = run(tag, bars, replace(best, cash_rate=cr, reentry_cooldown=cd)).metrics()
            print(row(f"现金{cr * 100:.1f}%/冷却{cd}日", m))

    print("\n[9] 信号源交叉: 用价格指数出信号(看指数点位操作) vs 用本标全收益出信号")
    print(header()); print(bh_row(ref)); print("-" * 104)
    px_map = {"510720": "000151", "510880": "000015", "510300": "000300", "H00151": "000151", "H00015": "000015"}
    src = px_map.get(tag)
    if src:
        m = run(tag, bars, replace(best, signal_from=src)).metrics()
        print(row(f"信号源={src}(价格指数)", m))
    print(row("信号源=本标全收益", ref.metrics()))


def _label_of(cfg: Cfg) -> str:
    for label, c in zoo():
        if (c.exit_rule, c.exit_ma, c.target, c.stop, c.trail, c.chandelier, c.max_hold, c.dev_k, c.slope_exit, c.hard_stop) == (
            cfg.exit_rule, cfg.exit_ma, cfg.target, cfg.stop, cfg.trail, cfg.chandelier, cfg.max_hold, cfg.dev_k, cfg.slope_exit, cfg.hard_stop
        ):
            return label
    return f"{cfg.exit_rule}(exit_ma={cfg.exit_ma},target={cfg.target},stop={cfg.stop},trail={cfg.trail},max_hold={cfg.max_hold})"


def walk_forward(tag: str, cfg: Cfg, segs: list[tuple[str, str, str]]) -> None:
    """子区间一致性: 每段向前多给 400 自然日做 MA250 暖机, 避免段首无信号。"""
    bars = bars_of(tag)
    print(f"\n[8] 子区间一致性(walk-forward, 每段已预留暖机): {tag}")
    print(header())
    for lab, s, e in segs:
        warm = (_d.fromisoformat(s) - timedelta(days=400)).isoformat()
        r = run(tag, bars, replace(cfg, start=warm, end=e))
        m = r.metrics()
        print(row(lab, m))
        if m:
            print(f"{'':<34}实际窗口 {m['window']} ({m['years']:.1f}年) 基准CAGR {m['bh_cagr'] * 100:+.2f}%")


def sub_period_table(tag: str, cfg: Cfg) -> None:
    bars = [b for b in bars_of(tag) if b["date"] >= "2005-01-01"]
    if len(bars) < 500:
        return
    segs = [
        ("2005-2009(牛熊转折)", "2005-01-01", "2009-12-31"),
        ("2010-2013(震荡下行)", "2010-01-01", "2013-12-31"),
        ("2014-2016(杠杆牛熊)", "2014-01-01", "2016-12-31"),
        ("2017-2019(价值/贸易战)", "2017-01-01", "2019-12-31"),
        ("2020-2022(疫情+熊市)", "2020-01-01", "2022-12-31"),
        ("2023-2026(红利牛市)", "2023-01-01", "2026-12-31"),
    ]
    walk_forward(tag, cfg, segs)


# ---------------------------------------------------------------- P4 逐笔归因
def trade_report(tag: str, cfg: Cfg, label: str, horizon=(20, 60, 120)) -> None:
    bars = bars_of(tag)
    r = run(tag, bars, cfg)
    closes = [b["close"] for b in r.bars]
    n = len(closes)
    sec(f"P4 逐笔归因 — {tag} {name_of(tag)} | 卖点: {label}")
    m = r.metrics()
    if not m:
        print("  数据不足")
        return
    print(f"  窗口 {m['window']} ({m['years']:.1f}年) 交易 {m['n_trades']} 笔 胜率 {m['win_rate'] * 100:.0f}% "
          f"总收益 {m['total_ret'] * 100:+.1f}% CAGR {m['cagr'] * 100:+.2f}% MDD {m['mdd'] * 100:.1f}% "
          f"Sharpe {m['sharpe']:.2f} 暴露 {m['exposure'] * 100:.0f}%")
    print(f"  基准买入持有: 总收益 {m['bh_total_ret'] * 100:+.1f}% CAGR {m['bh_cagr'] * 100:+.2f}% "
          f"MDD {m['bh_mdd'] * 100:.1f}% Sharpe {m['bh_sharpe']:.2f}")
    print(f"  持仓期平均最大浮盈 {m['avg_peak_gain'] * 100:+.1f}% → 实现 {sum(t.gross for t in r.trades) / max(len(r.trades), 1) * 100:+.1f}% "
          f"(平均回吐 {m['avg_giveback'] * 100:.1f}pp = '坐电梯'程度)")
    print(f"\n  {'信号日':<12}{'入场日':<12}{'入场价':>9}{'出场日':<12}{'出场价':>9}{'收益':>9}{'持仓':>6}  {'峰值':>8}{'谷值':>8}  卖后漂移        出场原因")
    for t in r.trades:
        drift = []
        for h in horizon:
            j = t.exit_i + h
            drift.append(f"T+{h}:{closes[j] / t.exit_px - 1:+6.1%}" if j < n else f"T+{h}:  n/a ")
        print(f"  {bars[t.entry_i - 1]['date'] if t.entry_i > 0 else '-':<12}{t.entry_date:<12}{t.entry_px:9.3f}"
              f"{t.exit_date:<12}{t.exit_px:9.3f}{t.gross * 100:+8.2f}%{t.days:5d}d  "
              f"{(t.peak_close / t.entry_px - 1) * 100:+7.1f}%{(t.trough_close / t.entry_px - 1) * 100:+7.1f}%  "
              f"{' '.join(drift)}  {t.reason}")
    # 卖早/卖晚统计
    late = [t for t in r.trades if t.exit_i + 60 < n and closes[t.exit_i + 60] / t.exit_px - 1 > 0.10]
    print(f"\n  '卖早'诊断: 卖出后 60 交易日标的再涨 >10% 的笔数 = {len(late)}/{len(r.trades)}")
    if late:
        for t in late[:8]:
            print(f"    {t.exit_date} 卖于 {t.exit_px:.3f} → 60日后 {closes[t.exit_i + 60]:.3f} "
                  f"({closes[t.exit_i + 60] / t.exit_px - 1:+.1%})")


def dca_benchmark(tag: str, start: str | None = None) -> dict:
    """定投基准: 每月首个交易日等额买入, 期末估值(含单边成本)。"""
    bars = bars_of(tag)
    if start:
        bars = [b for b in bars if b["date"] >= start]
    cost = 0.0003
    units, cash_spent, months = 0.0, 0.0, set()
    for b in bars:
        mk = b["date"][:7]
        if mk not in months:
            months.add(mk)
            units += 1.0 / (b["close"] * (1 + cost))
            cash_spent += 1.0
    final = units * bars[-1]["close"]
    yrs = max((__import__("datetime").date.fromisoformat(bars[-1]["date"]) - __import__("datetime").date.fromisoformat(bars[0]["date"])).days / 365.25, 1e-9)
    # 年化用 IRR 近似: 月投入等额, 用简单货币加权
    money_weighted = (final / cash_spent) ** (1 / (yrs * 0.5 + 1e-9)) - 1
    return {"total_ret": final / cash_spent - 1, "cagr_approx": money_weighted, "months": len(months), "years": yrs}


def main() -> None:
    print("=" * 100)
    print("「跌破250日均线买入」策略验证 — 实验报告")
    print("=" * 100)
    errs = self_test()
    print(f"引擎自检: {'全部通过 ✓' if not errs else '失败 ' + str(errs)}")
    print("\n测试床(全部为自建全收益/官方全收益口径, 已双源交叉验证分红与坏点清洗):")
    for t in (LIVE, MAIN, "000151", "510880", "H00015", "H00922", "H00824", "H00825", "510300", "H00300"):
        if t not in CANON:
            continue
        b = CANON[t]["bars"]
        yrs = len(b) / 243
        tot = b[-1]["close"] / b[0]["close"] - 1
        print(f"  {t:<8} {name_of(t)[:34]:<36} {b[0]['date']}~{b[-1]['date']} {len(b):>5}根 {yrs:5.1f}年 "
              f"累计{tot * 100:+8.1f}% CAGR{((1 + tot) ** (1 / yrs) - 1) * 100:+6.2f}% 分红{len(CANON[t].get('divs', []))}次")

    # ---------------- P1 事件研究 ----------------
    sec("P1 事件研究(第一性原理): 「跌破年线」这个动作本身有没有正期望?")
    print("说明: 事件 = 收盘价下穿 MA250(相邻事件间隔≥60交易日去重); 入场 = 信号次日开盘;")
    print("      对照组 = 同期任意交易日(每5日抽样)以同样方式入场; 收益为全收益口径。")
    for t in (MAIN, "510880", "H00015", "H00922", "H00300", LIVE):
        if t in CANON:
            event_study(t)

    # ---------------- P2 卖点动物园 ----------------
    print_zoo(run_zoo(MAIN), f"P2 卖点动物园 — {MAIN} {name_of(MAIN)} (21.8年, 单边成本0.03%, T+1开盘成交)")
    print("\n注: '超额CAGR' = 策略CAGR - 同窗口买入持有CAGR; 暴露 = 持仓天数占比。")

    # ---------------- P3 稳健性 ----------------
    # 用长历史选出候选卖点后做稳健性(选参依据: 夏普为主, 兼顾样本数与逻辑一致性)
    candidates = [
        Cfg(exit_rule="ma_cross_up", exit_ma=250),
        Cfg(exit_rule="ma_cross_up", exit_ma=120),
        Cfg(exit_rule="dev", exit_ma=250, dev_k=0.05),
        Cfg(exit_rule="trail", trail=0.10),
        Cfg(exit_rule="combo", target=0.20, trail=0.12),
        Cfg(exit_rule="never"),
    ]
    for c in candidates:
        sweep(MAIN, c)
    sub_period_table(MAIN, Cfg(exit_rule="ma_cross_up", exit_ma=250))
    sub_period_table(MAIN, Cfg(exit_rule="trail", trail=0.10))

    # ---------------- 跨标的一致性 ----------------
    sec("P3-9 跨标的一致性(同一卖点规则, 不同红利/宽基指数与实盘ETF)")
    for cfg, lab in [
        (Cfg(exit_rule="ma_cross_up", exit_ma=250), "对称回穿MA250"),
        (Cfg(exit_rule="trail", trail=0.10), "移动止损10%"),
        (Cfg(exit_rule="target", target=0.30), "止盈+30%"),
        (Cfg(exit_rule="never"), "永不卖"),
        (Cfg(mirror=True, exit_rule="ma_cross_down", exit_ma=250), "【对照】镜像顺势年线择时"),
    ]:
        print(f"\n  卖点 = {lab}")
        print(header())
        for t in (MAIN, "H00015", "H00922", "H00824", "H00825", "H00300", "H00905", "510880", "510300", LIVE):
            if t in CANON:
                r = run(t, bars_of(t), replace(cfg, cost=0.0003))
                print(row(f"{t} {name_of(t)[:16]}", r.metrics()))
                print(bh_row(r, f"   └ 买入持有基准"))

    # ---------------- P4 510720 实测 ----------------
    sec(f"P4 实盘标的 {LIVE} 实测(上市至今全history) — 注意样本量极小, 结论不具统计意义")
    b = bars_of(LIVE)
    print(f"  {LIVE} 上市 {b[0]['date']}, 共 {len(b)} 根; MA250 暖机后首个可信号日 = {b[250]['date']}; "
          f"有效信号窗口仅 {len(b) - 250} 个交易日 ≈ {(len(b) - 250) / 243:.2f} 年")
    for label, cfg in zoo():
        r = run(LIVE, b, replace(cfg, cost=0.0003))
        m = r.metrics()
        if m:
            print(row(label, m))
    print(bh_row(run(LIVE, b, Cfg(cost=0.0003))))
    trade_report(LIVE, Cfg(exit_rule="ma_cross_up", exit_ma=250), "对称回穿MA250")
    trade_report(LIVE, Cfg(exit_rule="never"), "永不卖")
    trade_report(MAIN, Cfg(exit_rule="ma_cross_up", exit_ma=250), "对称回穿MA250")
    trade_report(MAIN, Cfg(exit_rule="trail", trail=0.10), "移动止损10%")

    # ---------------- 定投基准与真实世界折扣 ----------------
    sec("P5 基准补充与真实世界折扣")
    for t in (MAIN, LIVE, "510880"):
        d = dca_benchmark(t)
        bh = run(t, bars_of(t), Cfg(exit_rule="never")).metrics()
        print(f"  {t}: 月定投 总收益 {d['total_ret'] * 100:+.1f}% ({d['months']}期, {d['years']:.1f}年, 货币加权年化≈{d['cagr_approx'] * 100:+.2f}%)"
              f" | 买入持有 总收益 {bh['total_ret'] * 100:+.1f}% CAGR {bh['cagr'] * 100:+.2f}%")
    print("\n  真实世界折扣(指数回测 → 实盘ETF可实现): 按实测年化跟踪差调整")
    for t, pp in TRACK_DIFF_PP.items():
        m = run(t, bars_of(t), Cfg(exit_rule="ma_cross_up", exit_ma=250)).metrics()
        if m:
            print(f"    {t}: 回测CAGR {m['cagr'] * 100:+.2f}% → 叠加跟踪差 {pp:+.2f}pp ≈ {m['cagr'] * 100 + pp:+.2f}% (仅持仓期, 空仓期不受影响)")
        ix = MAIN if t == "510720" else ("H00015" if t == "510880" else "H00300")
        mi = run(ix, bars_of(ix), Cfg(exit_rule="ma_cross_up", exit_ma=250)).metrics()
        if mi:
            exp = mi["exposure"]
            print(f"      同源指数 {ix} 同规则: CAGR {mi['cagr'] * 100:+.2f}%, 暴露 {exp * 100:.0f}% → "
                  f"按暴露折算跟踪损耗 {pp * exp:+.2f}pp ⇒ 实盘可实现 ≈ {mi['cagr'] * 100 + pp * exp:+.2f}%")


if __name__ == "__main__":
    main()
