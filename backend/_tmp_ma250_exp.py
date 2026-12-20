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

from dataclasses import replace

from _tmp_ma250_backtest import Cfg, run, self_test
from _tmp_ma250_report import (
    CANON,
    COLS,
    LIVE,
    MAIN,
    TRACK_DIFF_PP,
    bars_of,
    bh_metrics,
    bh_row,
    event_study,
    header,
    name_of,
    row,
    sec,
)
from _tmp_ma250_sweep import print_zoo, run_zoo, sweep, walk_forward, zoo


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
    print(
        f"  窗口 {m['window']} ({m['years']:.1f}年) 交易 {m['n_trades']} 笔 胜率 {m['win_rate'] * 100:.0f}% "
        f"总收益 {m['total_ret'] * 100:+.1f}% CAGR {m['cagr'] * 100:+.2f}% MDD {m['mdd'] * 100:.1f}% "
        f"Sharpe {m['sharpe']:.2f} 暴露 {m['exposure'] * 100:.0f}%"
    )
    print(
        f"  基准买入持有: 总收益 {m['bh_total_ret'] * 100:+.1f}% CAGR {m['bh_cagr'] * 100:+.2f}% "
        f"MDD {m['bh_mdd'] * 100:.1f}% Sharpe {m['bh_sharpe']:.2f}"
    )
    print(
        f"  持仓期平均最大浮盈 {m['avg_peak_gain'] * 100:+.1f}% → 实现 {sum(t.gross for t in r.trades) / max(len(r.trades), 1) * 100:+.1f}% "
        f"(平均回吐 {m['avg_giveback'] * 100:.1f}pp = '坐电梯'程度)"
    )
    print(
        f"\n  {'信号日':<12}{'入场日':<12}{'入场价':>9}{'出场日':<12}{'出场价':>9}{'收益':>9}{'持仓':>6}  {'峰值':>8}{'谷值':>8}  卖后漂移        出场原因"
    )
    for t in r.trades:
        drift = []
        for h in horizon:
            j = t.exit_i + h
            drift.append(f"T+{h}:{closes[j] / t.exit_px - 1:+6.1%}" if j < n else f"T+{h}:  n/a ")
        print(
            f"  {bars[t.entry_i - 1]['date'] if t.entry_i > 0 else '-':<12}{t.entry_date:<12}{t.entry_px:9.3f}"
            f"{t.exit_date:<12}{t.exit_px:9.3f}{t.gross * 100:+8.2f}%{t.days:5d}d  "
            f"{(t.peak_close / t.entry_px - 1) * 100:+7.1f}%{(t.trough_close / t.entry_px - 1) * 100:+7.1f}%  "
            f"{' '.join(drift)}  {t.reason}"
        )
    # 卖早/卖晚统计
    late = [t for t in r.trades if t.exit_i + 60 < n and closes[t.exit_i + 60] / t.exit_px - 1 > 0.10]
    print(f"\n  '卖早'诊断: 卖出后 60 交易日标的再涨 >10% 的笔数 = {len(late)}/{len(r.trades)}")
    if late:
        for t in late[:8]:
            print(
                f"    {t.exit_date} 卖于 {t.exit_px:.3f} → 60日后 {closes[t.exit_i + 60]:.3f} "
                f"({closes[t.exit_i + 60] / t.exit_px - 1:+.1%})"
            )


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
    yrs = max(
        (
            __import__("datetime").date.fromisoformat(bars[-1]["date"])
            - __import__("datetime").date.fromisoformat(bars[0]["date"])
        ).days
        / 365.25,
        1e-9,
    )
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
        print(
            f"  {t:<8} {name_of(t)[:34]:<36} {b[0]['date']}~{b[-1]['date']} {len(b):>5}根 {yrs:5.1f}年 "
            f"累计{tot * 100:+8.1f}% CAGR{((1 + tot) ** (1 / yrs) - 1) * 100:+6.2f}% 分红{len(CANON[t].get('divs', []))}次"
        )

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
                print(bh_row(r, "   └ 买入持有基准"))

    # ---------------- P4 510720 实测 ----------------
    sec(f"P4 实盘标的 {LIVE} 实测(上市至今全history) — 注意样本量极小, 结论不具统计意义")
    b = bars_of(LIVE)
    print(
        f"  {LIVE} 上市 {b[0]['date']}, 共 {len(b)} 根; MA250 暖机后首个可信号日 = {b[250]['date']}; "
        f"有效信号窗口仅 {len(b) - 250} 个交易日 ≈ {(len(b) - 250) / 243:.2f} 年"
    )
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
        print(
            f"  {t}: 月定投 总收益 {d['total_ret'] * 100:+.1f}% ({d['months']}期, {d['years']:.1f}年, 货币加权年化≈{d['cagr_approx'] * 100:+.2f}%)"
            f" | 买入持有 总收益 {bh['total_ret'] * 100:+.1f}% CAGR {bh['cagr'] * 100:+.2f}%"
        )
    print("\n  真实世界折扣(指数回测 → 实盘ETF可实现): 按实测年化跟踪差调整")
    for t, pp in TRACK_DIFF_PP.items():
        m = run(t, bars_of(t), Cfg(exit_rule="ma_cross_up", exit_ma=250)).metrics()
        if m:
            print(
                f"    {t}: 回测CAGR {m['cagr'] * 100:+.2f}% → 叠加跟踪差 {pp:+.2f}pp ≈ {m['cagr'] * 100 + pp:+.2f}% (仅持仓期, 空仓期不受影响)"
            )
        ix = MAIN if t == "510720" else ("H00015" if t == "510880" else "H00300")
        mi = run(ix, bars_of(ix), Cfg(exit_rule="ma_cross_up", exit_ma=250)).metrics()
        if mi:
            exp = mi["exposure"]
            print(
                f"      同源指数 {ix} 同规则: CAGR {mi['cagr'] * 100:+.2f}%, 暴露 {exp * 100:.0f}% → "
                f"按暴露折算跟踪损耗 {pp * exp:+.2f}pp ⇒ 实盘可实现 ≈ {mi['cagr'] * 100 + pp * exp:+.2f}%"
            )


if __name__ == "__main__":
    main()

__all__ = ["COLS", "bh_metrics"]
