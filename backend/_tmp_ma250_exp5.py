"""实验专用(非生产): 第五轮 — 对"止盈+10%"这个唯一跑赢过的卖点做穷尽式拷问。

第四轮发现: 对称回穿年线在 7/7 起点跑输, 但止盈+10% 在 5/7 起点跑赢买持、
Sharpe 在 6/7 起点超过买持。本轮回答三个"它是不是运气"的问题:
  M) 逐笔运气依赖: 2008-05-15 那笔恰好在大崩盘前 2 个月止盈离场 — 把它排除后还赢吗?
  N) 参数邻域稳健性: 止盈档位 5/8/10/12/15/20/25% 是否同向优良(防单点噪声峰)?
  O) 跨标的一致性: 同一止盈规则在 9 个红利/宽基指数与 2 个实盘 ETF 上的超额与 Sharpe。

用法: cd backend && ../.venv/bin/python _tmp_ma250_exp5.py > /tmp/ma250/report5.txt
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date as _d
from datetime import timedelta

from _tmp_ma250_backtest import Cfg, load_canon, run
from _tmp_ma250_exp import bh_metrics, name_of, sec

CANON = load_canon()
ALL = ["H00151", "H00015", "H00922", "H00824", "H00825", "H00300", "H00905", "510880", "510300", "510720"]
STARTS = [
    "2006-01-01",
    "2008-01-01",
    "2008-06-01",
    "2009-01-01",
    "2010-01-01",
    "2013-01-01",
    "2016-01-01",
    "2019-01-01",
    "2022-01-01",
]


def bars_of(t: str) -> list[dict]:
    return CANON[t]["bars"]


def pair(tag: str, cfg: Cfg, start: str) -> tuple[dict, dict]:
    """按指定起点回测; 向前多给 400 自然日做 MA250 暖机, 使实际窗口≈[start, 末尾]。"""
    warm = (_d.fromisoformat(start) - timedelta(days=400)).isoformat()
    bars = [b for b in bars_of(tag) if b["date"] >= warm]
    r = run(tag, bars, replace(cfg, cost=0.0003))
    return r.metrics(), bh_metrics(r)


def luck_dependence() -> None:
    sec("M) 逐笔运气依赖 — 排除 2008-05-15 那笔'崩盘前止盈'后, 止盈+10% 还跑赢吗?")
    print("  背景: H00151 上止盈+10% 的关键两笔 —— 2008-03-19 入场, 2008-05-15 以 +11.52% 止盈")
    print("        (恰好在大崩盘前 2 个月离场); 紧接着 2008-05-21 再入场, 被套 1603 个交易日")
    print("        (期间最大浮亏 -57.1%), 直到 2014-12-23 才以 +12.22% 解套。")
    print("  检验: 把回测起点推到该笔之后(2008-06-01), 看超额是否消失。")
    print("  注: 每个起点已向前预留 400 自然日暖机, 故'2008-01起'的实际交易窗口≈ 2008-01 起。\n")
    for cfg, lab in [
        (Cfg(exit_rule="target", target=0.10), "止盈+10%"),
        (Cfg(exit_rule="target", target=0.10, hard_stop=0.20), "止盈+10%+硬止损-20%"),
        (Cfg(exit_rule="ma_cross_up", exit_ma=250), "对称回穿MA250"),
    ]:
        print(f"  【{lab}】")
        print("    " + "起点".ljust(12) + "".join(s[:7].rjust(11) for s in STARTS))
        line_ex = "    " + "超额CAGR".ljust(12)
        line_sh = "    " + "Sharpe对比".ljust(12)
        for s in STARTS:
            m, bm = pair("H00151", cfg, s)
            line_ex += f"{m['excess_cagr'] * 100:+.1f}pp".rjust(11) if m else "n/a".rjust(11)
            line_sh += f"{m['sharpe']:.2f}/{bm['sharpe']:.2f}".rjust(11) if m else "n/a".rjust(11)
        print(line_ex)
        print(line_sh)
        print()


def neighborhood() -> None:
    sec("N) 参数邻域稳健性 — 止盈档位扫描(防单点噪声峰)")
    for tag in ("H00151", "H00922", "510880"):
        print(f"\n  【{tag} {name_of(tag)}】")
        print(
            "    "
            + "止盈档".ljust(10)
            + "".join(s[:4] + "起超额".rjust(12) for s in STARTS[:1] + STARTS[1:5])
            + "   为负起点数"
        )
        for tg in (0.05, 0.08, 0.10, 0.12, 0.15, 0.20, 0.25):
            line = f"    +{tg * 100:.0f}%".ljust(10)
            neg = 0
            for s in STARTS[:5]:
                m, _ = pair(tag, Cfg(exit_rule="target", target=tg), s)
                if m:
                    line += f"{m['excess_cagr'] * 100:+.1f}pp".rjust(12)
                    neg += 1 if m["excess_cagr"] < 0 else 0
                else:
                    line += "n/a".rjust(12)
            print(line + f"      {neg}/5")
        print("    硬止损叠加(起点2008-01-01, 止盈+10%):")
        for hs in (None, 0.15, 0.20, 0.25, 0.30, 0.40):
            m, bm = pair(tag, Cfg(exit_rule="target", target=0.10, hard_stop=hs), "2008-01-01")
            if m:
                lab = "无硬止损" if hs is None else f"-{hs * 100:.0f}%"
                print(
                    f"      {lab:<8} CAGR {m['cagr'] * 100:+6.2f}% (买持 {bm['cagr'] * 100:+6.2f}%)  "
                    f"MDD {m['mdd'] * 100:6.1f}% (买持 {bm['mdd'] * 100:6.1f}%)  "
                    f"Sharpe {m['sharpe']:.2f} (买持 {bm['sharpe']:.2f})  Calmar {m['calmar']:.3f} (买持 {bm['calmar']:.3f})  "
                    f"笔数 {m['n_trades']}  最长锁定 {m['max_lock_years']:.1f}年  单笔最深浮亏 {m['worst_trough'] * 100:.1f}%"
                )


def cross_asset() -> None:
    sec("O) 跨标的一致性 — 止盈+10%(与+硬止损-20%) 在 10 个标的 × 5 个起点上的超额CAGR")
    for cfg, lab in [
        (Cfg(exit_rule="target", target=0.10), "止盈+10%"),
        (Cfg(exit_rule="target", target=0.10, hard_stop=0.20), "止盈+10%+硬止损-20%"),
    ]:
        print(f"\n  【{lab}】")
        print(
            "    "
            + "标的".ljust(34)
            + "".join(s[:4] + "起".rjust(10) for s in STARTS[:5])
            + "  负数"
            + "   Sharpe胜/负"
        )
        for tag in ALL:
            line = "    " + f"{tag} {name_of(tag)[:16]}".ljust(34)
            neg = sw = sl = 0
            for s in STARTS[:5]:
                m, bm = pair(tag, cfg, s)
                if not m:
                    line += "n/a".rjust(10)
                    continue
                line += f"{m['excess_cagr'] * 100:+.1f}pp".rjust(10)
                neg += 1 if m["excess_cagr"] < 0 else 0
                if m["sharpe"] > bm["sharpe"]:
                    sw += 1
                else:
                    sl += 1
            print(line + f"    {neg}/5      {sw}胜{sl}负")


def main() -> None:
    print("=" * 104)
    print("第五轮: 对唯一跑赢过的'止盈+10%'做穷尽式拷问")
    print("=" * 104)
    luck_dependence()
    neighborhood()
    cross_asset()


if __name__ == "__main__":
    main()
