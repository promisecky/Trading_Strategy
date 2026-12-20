# mypy: ignore-errors
"""寻底策略验证实验: 沪深300全收益(H00300) 跌破 二级债基指数 → 买点。

独立实验脚本(不碰生产代码)。流程:
  1) 拉数: H00300/000300 中证官网; 二级债基代理=申万宏源债券增强基金指数 807240
     (二级债基类别指数, 2006-12-29 起, 与万得 885007.WI 同口径类别);
     备选代理: 中债-综合指数(财富) 纯债下界。
  2) 数据验证: 交易日对齐/涨跌幅自洽/全收益-价格指数比平滑性/缺口检查。
  3) 信号: 归一化(同基日)后 eq < bond 状态翻转(跌破)为事件; 防 whipsaw 确认天数可选。
  4) 事件研究: 各事件前瞻 20/60/120/250/500 日收益、250 日内最大不利偏移。
用法: .venv/bin/python backend/_tmp_bottom_cross.py [stage]
  stage: fetch / validate / events (默认全跑)
"""

from __future__ import annotations

import os
import sys

from _tmp_bottom_data import (
    CACHE,
    CACHE_DIR,
    CS_HEADERS,
    CS_URL,
    PROXY_ADDR,
    SW_URL,
    fetch_cbond_wealth,
    fetch_csindex_full,
    fetch_sw_fund_index,
    load,
)
from _tmp_bottom_events import IDLE_YIELD, TRADING_DAYS_PER_YEAR, build_norm, detect_episodes, detect_events, validate
from _tmp_bottom_returns import bh_metrics, fwd_stats, run_portfolio, show_m

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BASE_DEFAULT = "2006-12-29"  # 申万债线首日=两线共同起点(对应用户图表的同基归一)


def run_analysis(data: dict, stage: str) -> None:
    last = min(data["h00300"][-1]["date"], data["sw807240"][-1]["date"])
    win_start = f"{int(last[:4]) - 10}{last[4:]}"  # 近10年窗口
    print(f"\n== 信号与回测 (最后共同日 {last}, 近10年窗口 {win_start} 起) ==")
    dates, eq, bond = build_norm(data, BASE_DEFAULT)
    episodes, below, tranches = detect_episodes(dates, eq, bond, confirm=3, gap=20)
    above_run = []
    run = 0
    for b in below:
        run = 0 if b else run + 1
        above_run.append(run)
    print(f"基日 {BASE_DEFAULT}: 底部区 {len(episodes)} 个 (confirm=3, gap=20), 区内加仓点共 {len(tranches)} 个")
    print("  区起        区终        交易日  加仓  区起ratio  f250    f500   mdd250")
    for st_i, en_i, tr in episodes:
        s = fwd_stats(dates, eq, bond, below, st_i, horizons=(250, 500))

        def f(x):
            return "   n/a" if x is None else f"{x:7.1f}"

        print(
            f"  {dates[st_i]}  {dates[en_i]}  {en_i - st_i + 1:>5}  {len(tr):>4}  "
            f"{eq[st_i] / bond[st_i]:8.3f}  {f(s['f250'])} {f(s['f500'])} {f(s['mdd250'])}"
        )
    ep_starts = [tr[0] for _, _, tr in episodes]
    in_win = [i for i in ep_starts if dates[i] >= win_start]
    print(f"  近10年窗口内底部区 {len(in_win)} 个: {[dates[i] for i in in_win]}")

    if stage == "events":
        return
    print("\n== 组合回测 (近10年窗口, 每区投入1/3权益, 空仓现金2%年化, 未扣成本) ==")
    for rule in ("HOLD250", "HOLD500", "EXIT_EPISODE", "TARGET30"):
        m, trades, _ = run_portfolio(
            dates, eq, bond, below, ep_starts, rule, lag=1, start=win_start, above_run=above_run
        )
        show_m(f"区首买入 {rule}", m)
        for t in trades:
            print(f"      入 {t['entry_date']}  出 {t['sell_date']}  收益 {t['ret_pct']:+7.1f}%")
    m, trades, _ = run_portfolio(
        dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1, start=win_start, above_run=above_run
    )
    show_m("区内加仓(每跌破点1/3)", m)
    for t in trades:
        print(f"      入 {t['entry_date']}  出 {t['sell_date']}  收益 {t['ret_pct']:+7.1f}%")
    m, _, _ = run_portfolio(
        dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1, start=win_start, above_run=above_run, idle="bond"
    )
    show_m("区内加仓+二级债基底仓", m)
    print("  基线:")
    show_m("H00300TR 买入持有", bh_metrics(dates, eq, win_start))
    show_m("二级债基 买入持有", bh_metrics(dates, bond, win_start))
    show_m("60/40 静态(日再平衡)", bh_metrics(dates, [0.6 * a + 0.4 * b for a, b in zip(eq, bond)], win_start))

    print("\n== 全期(2007起, 上下文参考) ==")
    for rule in ("HOLD250", "EXIT_EPISODE"):
        m, _, _ = run_portfolio(dates, eq, bond, below, ep_starts, rule, lag=1, start="2007-01-01", above_run=above_run)
        show_m(f"区首买入 {rule}", m)
    m, _, _ = run_portfolio(
        dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1, start="2007-01-01", above_run=above_run
    )
    show_m("区内加仓", m)
    m, _, _ = run_portfolio(
        dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1, start="2007-01-01", above_run=above_run, idle="bond"
    )
    show_m("区内加仓+二级债基底仓", m)
    show_m("H00300TR 买入持有", bh_metrics(dates, eq, "2007-01-01"))

    print("\n== 对抗性敏感性 (近10年窗口, CAGR%) ==")
    print("  配置                                    区数  HOLD250  EXIT_EPISODE")

    def grid_row(tag, d2, e2, b2, confirm, gap, lag, entries="zone"):
        eps2, bl2, tr2 = detect_episodes(d2, e2, b2, confirm=confirm, gap=gap)
        ar2 = []
        r = 0
        for b in bl2:
            r = 0 if b else r + 1
            ar2.append(r)
        ent = [t[0] for _, _, t in eps2] if entries == "zone" else tr2
        r1 = run_portfolio(d2, e2, b2, bl2, ent, "HOLD250", lag=lag, start=win_start, above_run=ar2, gap=gap)[0]
        r2 = run_portfolio(d2, e2, b2, bl2, ent, "EXIT_EPISODE", lag=lag, start=win_start, above_run=ar2, gap=gap)[0]
        nw = sum(1 for i in ent if d2[i] >= win_start)
        print(f"  {tag:<38}  {nw:>4}  {r1['cagr_pct']:>7.2f}  {r2['cagr_pct']:>12.2f}")

    for base in (BASE_DEFAULT, "2009-12-31", "2012-12-31", "2015-12-31"):
        d2, e2, b2 = build_norm(data, base)
        grid_row(f"基日{base}", d2, e2, b2, 3, 20, 1)
    for drift in (-0.01, 0.0, 0.01):
        d2, e2, b2 = build_norm(data, BASE_DEFAULT, drift=drift)
        grid_row(f"债线漂移{drift:+.0%}/年", d2, e2, b2, 3, 20, 1)
    for confirm, gap in ((1, 20), (3, 20), (5, 20), (3, 10), (3, 40)):
        grid_row(f"confirm={confirm} gap={gap}", dates, eq, bond, confirm, gap, 1)
    for lag in (0, 1, 2):
        grid_row(f"执行滞后{lag}天", dates, eq, bond, 3, 20, lag)
    grid_row("区内加仓(每跌破点)", dates, eq, bond, 3, 20, 1, entries="tranche")
    for base in (BASE_DEFAULT, "2012-12-31", "2015-12-31"):
        d2, e2, b2 = build_norm(data, base)
        grid_row(f"区内加仓 基日{base}", d2, e2, b2, 3, 20, 1, entries="tranche")
    for drift in (-0.01, 0.01):
        d2, e2, b2 = build_norm(data, BASE_DEFAULT, drift=drift)
        grid_row(f"区内加仓 债线漂移{drift:+.0%}", d2, e2, b2, 3, 20, 1, entries="tranche")
    if data.get("cbond"):
        d2, e2, b2 = build_norm(data, BASE_DEFAULT, bond_key="cbond")
        grid_row("债线=中债综合财富(纯债下界)", d2, e2, b2, 3, 20, 1)
    else:
        print("  债线=中债综合财富: 无数据(跳过)")


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    data = load()
    if stage in ("all", "validate"):
        validate(data)
    if stage in ("all", "events", "backtest"):
        run_analysis(data, stage)

__all__ = [
    "CACHE",
    "CACHE_DIR",
    "CS_HEADERS",
    "CS_URL",
    "IDLE_YIELD",
    "PROXY_ADDR",
    "SW_URL",
    "TRADING_DAYS_PER_YEAR",
    "detect_events",
    "fetch_cbond_wealth",
    "fetch_csindex_full",
    "fetch_sw_fund_index",
]
