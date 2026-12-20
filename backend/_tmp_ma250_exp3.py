"""实验专用(非生产): 第三轮 — 账务自校验 / 异常值依赖 / 分年度归因 / 核心底仓+战术加仓。

前两轮已证明: 在 21.8 年同源指数与 10 个标的上, "跌破年线买入"配任意卖点都跑输
买入持有, 且事件本身无统计显著性, 510720 上的好成绩样本外全部失效。本轮回答最后
三个问题:
  G) 收益是否只靠一两笔运气交易(异常值依赖)?
  H) 分年度看, 它在什么行情下赢/输(是否只是"熊市少亏")?
  I) 真实用法 — 本来就打算长期持有红利国企, 只用闲钱在跌破年线时加仓, 有帮助吗?

用法: cd backend && ../.venv/bin/python _tmp_ma250_exp3.py > /tmp/ma250/report3.txt
"""

from __future__ import annotations

from dataclasses import replace

from _tmp_ma250_backtest import Cfg, Result, load_canon, run, self_test
from _tmp_ma250_exp import LIVE, MAIN, bh_row, header, name_of, row, sec

CANON = load_canon()
VARIANTS = [
    ("对称回穿MA250", Cfg(exit_rule="ma_cross_up", exit_ma=250)),
    ("止盈+10%", Cfg(exit_rule="target", target=0.10)),
    ("止盈+10%+硬止损-30%", Cfg(exit_rule="target", target=0.10, hard_stop=0.30)),
    ("时间止损250日", Cfg(exit_rule="time", max_hold=250)),
    ("回穿MA60", Cfg(exit_rule="ma_cross_up", exit_ma=60)),
]


def bars_of(t: str) -> list[dict]:
    return CANON[t]["bars"]


def net_gross(r: Result) -> list[float]:
    """逐笔净收益(含双边成本), 用于异常值依赖分析。"""
    c = r.cfg.cost
    return [t.exit_px * (1 - c) / (t.entry_px * (1 + c)) - 1 for t in r.trades if t.exit_i >= 0]


def outlier_dependence() -> None:
    sec("G) 异常值依赖 — 去掉最好的 1/2/3 笔交易后, 策略还剩多少?")
    bars = bars_of(MAIN)
    yrs_all = None
    print(f"\n  标的 {MAIN} {name_of(MAIN)} (全进全出、零现金利息下: 期末净值 ≡ 逐笔净收益连乘积, 已通过引擎自检)")
    print(
        f"  {'卖点':<22}{'笔数':>5}{'完整年化':>10}{'去最好1笔':>11}{'去最好2笔':>11}{'去最好3笔':>11}{'最好单笔':>10}{'前3笔贡献':>11}"
    )
    for lab, cfg in VARIANTS:
        r = run(MAIN, bars, replace(cfg, cost=0.0003, cash_rate=0.0))
        g = sorted(net_gross(r), reverse=True)
        yrs = r.metrics()["years"]
        yrs_all = yrs
        full = 1.0
        for x in g:
            full *= 1 + x
        rows = []
        for k in (1, 2, 3):
            p = 1.0
            for x in g[k:]:
                p *= 1 + x
            rows.append(p ** (1 / yrs) - 1)
        top3 = 1.0
        for x in g[:3]:
            top3 *= 1 + x
        print(
            f"  {lab:<22}{len(g):>5}{(full ** (1 / yrs) - 1) * 100:>9.2f}%"
            f"{rows[0] * 100:>10.2f}%{rows[1] * 100:>10.2f}%{rows[2] * 100:>10.2f}%"
            f"{g[0] * 100:>9.1f}%{(top3 - 1) * 100:>10.1f}%"
        )
    bh = run(MAIN, bars, Cfg(exit_rule="never", cost=0.0003)).metrics()
    print(f"\n  对照: 买入持有年化 {bh['bh_cagr'] * 100:+.2f}% ({bh['window']}, {yrs_all:.1f}年)")
    print("  解读: 若'去最好1~3笔'后年化大幅塌陷甚至转负, 说明收益由极少数行情贡献, 不具备可重复性。")


def yearly_attribution() -> None:
    sec("H) 分年度归因 — 它在哪种行情下赢/输?")
    bars = bars_of(MAIN)
    for lab, cfg in VARIANTS[:3]:
        r = run(MAIN, bars, replace(cfg, cost=0.0003))
        eq = dict(zip(r.dates, r.equity))
        bh = dict(zip(r.bh_dates, r.bh_curve))
        years = sorted({d[:4] for d in r.dates})
        print(f"\n  【{lab}】 分年度收益对比 (策略 vs 买入持有 vs 超额)")
        print(f"  {'年份':<6}{'策略':>10}{'买持':>10}{'超额':>10}{'策略仓位天数占比':>18}")
        win = lose = 0
        for y in years:
            ds = [d for d in r.dates if d[:4] == y]
            if len(ds) < 20:
                continue
            d0, d1 = ds[0], ds[-1]
            prev = [d for d in r.dates if d < d0]
            base_eq = eq[prev[-1]] if prev else eq[d0]
            base_bh = bh[prev[-1]] if prev else bh[d0]
            rs = eq[d1] / base_eq - 1
            rb = bh[d1] / base_bh - 1
            expo = sum(1 for d in ds if dict(zip(r.dates, r.in_pos)).get(d)) / len(ds)
            if rs > rb:
                win += 1
            else:
                lose += 1
            print(f"  {y:<6}{rs * 100:>9.1f}%{rb * 100:>9.1f}%{(rs - rb) * 100:>+9.1f}pp{expo * 100:>16.0f}%")
        print(f"  → 跑赢买持的年份 {win} 个, 跑输 {lose} 个")


def core_plus_tactical() -> None:
    sec("I) 真实用法 — 核心底仓长期持有 + 闲钱在跌破年线时战术加仓")
    print("  说明: core=首日开盘买入并永久持有的底仓比例, 其余资金按'跌破年线买入/卖点'做战术;")
    print("        core=100% 即纯买入持有, core=0% 即纯择时。暴露列仅指战术仓的持仓占比。")
    for tag in (MAIN, LIVE):
        bars = bars_of(tag)
        if len(bars) < 300:
            continue
        print(f"\n  【{tag} {name_of(tag)}】")
        print(header())
        base = run(tag, bars, Cfg(cost=0.0003, core_weight=1.0))
        print(bh_row(base))
        print("-" * 104)
        for cw in (0.0, 0.3, 0.5, 0.7, 1.0):
            for lab, cfg in [
                ("永不卖(战术仓也不卖)", Cfg(exit_rule="never")),
                ("对称回穿MA250", Cfg(exit_rule="ma_cross_up", exit_ma=250)),
                ("止盈+10%+硬止损-20%", Cfg(exit_rule="target", target=0.10, hard_stop=0.20)),
            ]:
                m = run(tag, bars, replace(cfg, cost=0.0003, core_weight=cw)).metrics()
                print(row(f"底仓{cw * 100:.0f}% + {lab}", m))
            print()


def recent_window() -> None:
    sec("J) 近期窗口(用户实际关心的红利牛市: 信号窗口≈ 2023-01 ~ 2026-10)")
    for tag in (MAIN, "H00922", "510720", "510880"):
        bars = bars_of(tag)
        print(f"\n  【{tag} {name_of(tag)}】 (start=2021-12-01 仅为预留 MA250 暖机)")
        print(header())
        base = run(tag, bars, Cfg(cost=0.0003, start="2021-12-01", end="2026-10-23"))
        bm = bh_metrics_local(base)
        print(bh_row(base) + f"   ←实际窗口 {bm['window']} ({bm['years']:.1f}年)")
        print("-" * 104)
        for lab, cfg in VARIANTS:
            m = run(tag, bars, replace(cfg, cost=0.0003, start="2021-12-01", end="2026-10-23")).metrics()
            print(row(lab, m))
        m = run(
            tag,
            bars,
            Cfg(mirror=True, exit_rule="ma_cross_down", exit_ma=250, cost=0.0003, start="2021-12-01", end="2026-10-23"),
        ).metrics()
        print(row("【对照】镜像顺势年线择时", m))


def bh_metrics_local(r: Result) -> dict:
    tmp = Result(cfg=r.cfg, tag=r.tag, equity=list(r.bh_curve), dates=list(r.bh_dates), in_pos=[True] * len(r.bh_curve))
    return tmp.metrics()


def main() -> None:
    print("=" * 104)
    print("第三轮: 账务自校验 / 异常值依赖 / 分年度归因 / 核心底仓+战术加仓")
    print("=" * 104)
    errs = self_test()
    print(
        f"引擎自检(含账务恒等式、core=100%等价买持、防前视截断、T+1、intraday价位合法): "
        f"{'全部通过 ✓' if not errs else '失败 ' + str(errs)}"
    )
    outlier_dependence()
    yearly_attribution()
    core_plus_tactical()
    recent_window()


if __name__ == "__main__":
    main()
