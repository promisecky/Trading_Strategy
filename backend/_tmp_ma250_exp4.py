"""实验专用(非生产): 第四轮 — 起始年份敏感性(排除"2006-2007 是一次性行情"的反驳)。

质疑: 策略长历史跑输, 会不会只是因为 2006-2007 那波不可重复的超级牛市里它空仓?
检验: 把回测起点依次后移到 2008/2010/2013/2016/2019/2022, 看"跑输买持"是否稳定成立。
另外补: 近期窗口里 策略 vs 月定投 的对比(定投是散户真正的替代方案)。

用法: cd backend && ../.venv/bin/python _tmp_ma250_exp4.py > /tmp/ma250/report4.txt
"""

from __future__ import annotations

import unicodedata
from dataclasses import replace
from datetime import date as _d
from datetime import timedelta

from _tmp_ma250_backtest import Cfg, load_canon, run
from _tmp_ma250_exp import LIVE, MAIN, bh_metrics, name_of, sec

CANON = load_canon()
VARIANTS = [
    ("对称回穿MA250", Cfg(exit_rule="ma_cross_up", exit_ma=250)),
    ("止盈+10%", Cfg(exit_rule="target", target=0.10)),
    ("止盈+10%+硬止损-20%", Cfg(exit_rule="target", target=0.10, hard_stop=0.20)),
    ("时间止损250日", Cfg(exit_rule="time", max_hold=250)),
    ("回穿MA60", Cfg(exit_rule="ma_cross_up", exit_ma=60)),
]
STARTS = ["2006-01-01", "2008-01-01", "2010-01-01", "2013-01-01", "2016-01-01", "2019-01-01", "2022-01-01"]


def bars_of(t: str) -> list[dict]:
    return CANON[t]["bars"]


def _dw(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def start_sensitivity() -> None:
    sec("K) 起始年份敏感性 — 跑输买持是否只是被 2006-2007 超级牛市拖累?")
    for tag in (MAIN, "H00922", "H00300"):
        bars = bars_of(tag)
        print(f"\n  【{tag} {name_of(tag)}】 各起点下 策略CAGR - 买持CAGR (pp/年)")
        print("  " + "卖点".ljust(22) + "".join(f"{s[:4]}起".rjust(11) for s in STARTS) + "   跑输起点数")
        for lab, cfg in VARIANTS:
            line = lab[:20].ljust(22)
            neg = 0
            for s in STARTS:
                warm = (_d.fromisoformat(s) - timedelta(days=400)).isoformat()
                r = run(tag, bars, replace(cfg, cost=0.0003, start=warm))
                m = r.metrics()
                if not m:
                    line += "n/a".rjust(11)
                    continue
                line += f"{m['excess_cagr'] * 100:+.1f}pp".rjust(11)
                neg += 1 if m["excess_cagr"] < 0 else 0
            line += f"      {neg}/{len(STARTS)}"
            print("  " + line)
        print("  " + "-" * 100)
        line = "买持自身CAGR".ljust(22)
        for s in STARTS:
            warm = (_d.fromisoformat(s) - timedelta(days=400)).isoformat()
            m = bh_metrics(run(tag, bars, Cfg(cost=0.0003, start=warm)))
            line += f"{m['cagr'] * 100:+.1f}%".rjust(11)
        print("  " + line)
        line = "买持Sharpe".ljust(22)
        for s in STARTS:
            warm = (_d.fromisoformat(s) - timedelta(days=400)).isoformat()
            m = bh_metrics(run(tag, bars, Cfg(cost=0.0003, start=warm)))
            line += f"{m['sharpe']:.2f}".rjust(11)
        print("  " + line)
        # 各起点下最好的那个卖点, 其 Sharpe 是否超过买持
        line = "策略最好Sharpe".ljust(22)
        beat = 0
        for s in STARTS:
            warm = (_d.fromisoformat(s) - timedelta(days=400)).isoformat()
            bhs = bh_metrics(run(tag, bars, Cfg(cost=0.0003, start=warm)))["sharpe"]
            best = max(
                run(tag, bars, replace(c, cost=0.0003, start=warm)).metrics().get("sharpe", -9) for _, c in VARIANTS
            )
            line += f"{best:.2f}".rjust(11)
            beat += 1 if best > bhs else 0
        print("  " + line + f"      超过买持的起点数 {beat}/{len(STARTS)}")


def dca_vs_strategy() -> None:
    sec("L) 近期窗口(2022-12~2026-10) — 策略 vs 月定投 vs 买入持有")
    from _tmp_ma250_exp import dca_benchmark

    for tag in (MAIN, LIVE, "510880", "H00922"):
        bars = bars_of(tag)
        sub = [b for b in bars if b["date"] >= "2022-12-12"]
        if len(sub) < 200:
            sub = [b for b in bars if b["date"] >= (bars[-1]["date"][:4] and "2025-01-01")]
        if len(sub) < 100:
            continue
        d = dca_benchmark(tag, start=sub[0]["date"])
        r = run(tag, bars, Cfg(exit_rule="never", cost=0.0003, start="2021-12-01", end=sub[-1]["date"]))
        m = bh_metrics(r)
        # 定投与策略/买持必须同窗口才可比: 按引擎实际起始日(MA250 暖机后)重算定投
        if m.get("window"):
            d = dca_benchmark(tag, start=m["window"].split("~")[0])
        best_lab, best_m = None, None
        for lab, cfg in VARIANTS:
            mm = run(tag, bars, replace(cfg, cost=0.0003, start="2021-12-01", end=sub[-1]["date"])).metrics()
            if mm and (best_m is None or mm["sharpe"] > best_m["sharpe"]):
                best_lab, best_m = lab, mm
        print(f"\n  【{tag} {name_of(tag)}】 统一窗口 {m.get('window', '?')} ({m.get('years', 0):.1f}年)")
        print(
            f"    买入持有   : 总收益 {m['total_ret'] * 100:+7.1f}%  年化 {m['cagr'] * 100:+6.2f}%  MDD {m['mdd'] * 100:6.1f}%  Sharpe {m['sharpe']:.2f}"
        )
        print(
            f"    月定投     : 总投入收益 {d['total_ret'] * 100:+7.1f}% ({d['months']}期)  货币加权年化≈ {d['cagr_approx'] * 100:+6.2f}%"
        )
        if best_m:
            print(
                f"    最优卖点({best_lab}): 总收益 {best_m['total_ret'] * 100:+7.1f}%  年化 {best_m['cagr'] * 100:+6.2f}%  "
                f"MDD {best_m['mdd'] * 100:6.1f}%  Sharpe {best_m['sharpe']:.2f}  仅 {best_m['n_trades']} 笔交易"
            )
        print("    ⚠ 该窗口交易笔数极少, 属样本内择优; 同规则在 21.8 年全历史上的表现见 report.txt/report2.txt")


def main() -> None:
    print("=" * 104)
    print("第四轮: 起始年份敏感性 + 定投对照")
    print("=" * 104)
    start_sensitivity()
    dca_vs_strategy()


if __name__ == "__main__":
    main()
