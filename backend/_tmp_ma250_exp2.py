"""实验专用(非生产): MA250 策略的第二轮对抗性测试(样本外/显著性/建设性变体)。

第一轮(P1~P5, 见 report.txt)结论: 在 21.8 年同源指数与 10 个标的上, "跌破年线买入"
+任意卖点均跑输买入持有 6~12pp/年。本轮专门攻击"会不会是小样本运气/口径问题":

  A) 样本外验证: 把 510720(1.4年, 3~6笔)上"跑赢"的卖点搬到长历史与其他标的;
  B) 止盈 × 硬止损 网格: 唯一可能同时"保留右尾+截断左尾"的结构;
  C) 510720 信号口径三对照: 全收益 / 原始价(不复权看图) / 价格指数点位;
  D) 揭示"100%胜率"幻觉: 止盈类规则的锁定期与期间最大浮亏逐笔归因;
  E) 事件研究显著性: 重叠窗口 + 移动块自助法(block bootstrap)校正自相关;
  F) 估值门控变体: 仅当指数 PE 处于 as-of 扩张窗口低分位时才允许买入。

用法: cd backend && ../.venv/bin/python _tmp_ma250_exp2.py > /tmp/ma250/report2.txt
"""

from __future__ import annotations

import random
from dataclasses import replace

from _tmp_ma250_backtest import Cfg, Result, load_canon, ma_series, run
from _tmp_ma250_exp import LIVE, MAIN, bh_row, header, name_of, row, sec

CANON = load_canon()
LONG = ["H00151", "H00015", "H00922", "H00824", "H00825", "H00300", "H00905", "510880", "510300"]


def bars_of(t: str) -> list[dict]:
    return CANON[t]["bars"]


def show(r: Result, label: str) -> None:
    print(row(label, r.metrics()))


# ---------------------------------------------------------------- A 样本外验证
def out_of_sample() -> None:
    sec("A) 样本外验证 — 510720(1.41年信号窗口)上'跑赢买持'的卖点, 换到长历史还成立吗?")
    live = bars_of(LIVE)
    print(f"\n  第一步: 在 {LIVE} 上按 CAGR 排序的前 8 个卖点(样本内, 仅 1.41 年 / 2~6 笔交易):")
    from _tmp_ma250_exp import zoo

    scored = []
    for label, cfg in zoo():
        m = run(LIVE, live, replace(cfg, cost=0.0003)).metrics()
        if m and m["n_trades"] >= 1:
            scored.append((m["cagr"], m["sharpe"], label, cfg, m))
    scored.sort(key=lambda x: -x[0])
    print(header())
    print(bh_row(run(LIVE, live, Cfg(cost=0.0003))))
    print("-" * 104)
    for cagr, shp, label, cfg, m in scored[:8]:
        print(row(label, m))

    print("\n  第二步: 把这 8 个卖点原封不动搬到长历史/其他标的(样本外), 看超额CAGR是否仍为正:")
    top = scored[:8]
    cols = [t for t in LONG]
    print("\n  " + "卖点".ljust(30) + "".join(t.rjust(11) for t in cols) + "   样本外为正数")
    for _, _, label, cfg, _ in top:
        line = label[:28].ljust(30)
        pos = 0
        for t in cols:
            m = run(t, bars_of(t), replace(cfg, cost=0.0003)).metrics()
            if not m:
                line += "n/a".rjust(11)
                continue
            line += f"{m['excess_cagr'] * 100:+.1f}pp".rjust(11)
            pos += 1 if m["excess_cagr"] > 0 else 0
        line += f"      {pos}/{len(cols)}"
        print("  " + line)
    print("\n  第三步: 同样 8 个卖点在长历史上的完整指标(以 H00151 为例):")
    print(header())
    print(bh_row(run(MAIN, bars_of(MAIN), Cfg(cost=0.0003))))
    print("-" * 104)
    for _, _, label, cfg, _ in top:
        print(row(label, run(MAIN, bars_of(MAIN), replace(cfg, cost=0.0003)).metrics()))


# ---------------------------------------------------------------- B 止盈×硬止损
def target_stop_grid() -> None:
    sec("B) 止盈 × 硬止损 网格 — 唯一可能'保留右尾 + 截断左尾'的结构 (H00151, 21.8年)")
    bars = bars_of(MAIN)
    print(header())
    print(bh_row(run(MAIN, bars, Cfg(cost=0.0003))))
    print("-" * 104)
    for tg in (0.05, 0.10, 0.15, 0.20):
        for hs in (0.10, 0.15, 0.20, 0.30):
            m = run(MAIN, bars, Cfg(exit_rule="target", target=tg, hard_stop=hs, cost=0.0003)).metrics()
            print(row(f"止盈+{tg * 100:.0f}% / 硬止损-{hs * 100:.0f}%", m))
    print("\n  同网格跨标的超额CAGR(pp) — 检验结论是否依赖标的:")
    grid = [(tg, hs) for tg in (0.05, 0.10, 0.20) for hs in (0.15, 0.30)]
    print("  " + "止盈/硬止损".ljust(16) + "".join(t.rjust(11) for t in LONG))
    for tg, hs in grid:
        line = f"+{tg * 100:.0f}%/-{hs * 100:.0f}%".ljust(16)
        for t in LONG:
            m = run(t, bars_of(t), Cfg(exit_rule="target", target=tg, hard_stop=hs, cost=0.0003)).metrics()
            line += f"{m['excess_cagr'] * 100:+.1f}pp".rjust(11) if m else "n/a".rjust(11)
        print("  " + line)


# ---------------------------------------------------------------- C 信号口径
def signal_basis() -> None:
    sec(f"C) {LIVE} 信号口径三对照 — 月度分红 ETF 的'看图口径'差异")
    bars = bars_of(LIVE)
    n_pe = sum(1 for b in bars if b.get("pe"))
    print(f"  ({LIVE} 携带指数PE的bar数: {n_pe}/{len(bars)})")
    base = Cfg(exit_rule="ma_cross_up", exit_ma=250, cost=0.0003)
    variants = [
        ("全收益TR(等价软件前复权)", base),
        ("原始价raw(不复权看图)", replace(base, signal_on="raw")),
        ("指数点位000151出信号", replace(base, signal_from="000151")),
        ("指数点位000151+原始价盈亏", replace(base, signal_from="000151")),
    ]
    print(header())
    print(bh_row(run(LIVE, bars, base)))
    print("-" * 104)
    for lab, cfg in variants[:3]:
        print(row(lab, run(LIVE, bars, cfg).metrics()))
    # 长历史上同样对比(指数无 raw/TR 之分, 用 510880 检验月度/年度分红影响)
    print("\n  长历史同口径对照(510880, 年度分红, 19.7年真实OHLC):")
    print(header())
    b880 = bars_of("510880")
    print(bh_row(run("510880", b880, base)))
    print("-" * 104)
    print(row("全收益TR出信号", run("510880", b880, base).metrics()))
    print(row("原始价raw出信号", run("510880", b880, replace(base, signal_on="raw")).metrics()))
    print(row("价格指数000015出信号", run("510880", b880, replace(base, signal_from="000015")).metrics()))
    # 两种口径的信号日是否一致
    for tag, px in ((LIVE, "000151"), ("510880", "000015")):
        bb = bars_of(tag)
        c_tr = [b["close"] for b in bb]
        c_raw = [b["raw_close"] for b in bb]
        ma_tr, ma_raw = ma_series(c_tr, 250), ma_series(c_raw, 250)
        x_tr = {
            bb[i]["date"]
            for i in range(250, len(bb))
            if ma_tr[i] and ma_tr[i - 1] and c_tr[i] < ma_tr[i] and c_tr[i - 1] >= ma_tr[i - 1]
        }
        x_raw = {
            bb[i]["date"]
            for i in range(250, len(bb))
            if ma_raw[i] and ma_raw[i - 1] and c_raw[i] < ma_raw[i] and c_raw[i - 1] >= ma_raw[i - 1]
        }
        print(f"\n  {tag}: TR口径跌破信号 {len(x_tr)} 个, 原始价口径 {len(x_raw)} 个, 交集 {len(x_tr & x_raw)} 个")
        only_raw = sorted(x_raw - x_tr)
        if only_raw:
            print(f"    仅原始价口径触发(分红除息造成的假跌破): {only_raw}")


# ---------------------------------------------------------------- D 胜率幻觉
def win_rate_illusion() -> None:
    sec("D) '100%胜率'的代价 — 止盈类规则的锁定期与期间最大浮亏 (H00151, 21.8年)")
    bars = bars_of(MAIN)
    closes = [b["close"] for b in bars]
    for cfg, lab in [
        (Cfg(exit_rule="target", target=0.10, cost=0.0003), "止盈+10%"),
        (Cfg(exit_rule="time", max_hold=250, cost=0.0003), "时间止损250日"),
    ]:
        r = run(MAIN, bars, cfg)
        m = r.metrics()
        print(
            f"\n  【{lab}】 {m['n_trades']}笔 胜率{m['win_rate'] * 100:.0f}% CAGR{m['cagr'] * 100:+.2f}% "
            f"MDD{m['mdd'] * 100:.1f}% Sharpe{m['sharpe']:.2f} 平均持仓{m['avg_hold_days']:.0f}日"
        )
        print(
            f"  {'入场日':<12}{'出场日':<12}{'收益':>9}{'持仓d':>7}{'期间最大浮亏':>13}{'期间最大浮盈':>13}{'最长套牢(距入场最深)':>20}"
        )
        for t in r.trades:
            seg = closes[t.entry_i : t.exit_i + 1]
            trough = min(seg) / t.entry_px - 1 if seg else 0
            peak = max(seg) / t.entry_px - 1 if seg else 0
            print(
                f"  {t.entry_date:<12}{t.exit_date:<12}{t.gross * 100:+8.2f}%{t.days:6d}d"
                f"{trough * 100:+12.1f}%{peak * 100:+12.1f}%   {t.reason[:22]}"
            )


# ---------------------------------------------------------------- E 显著性
def significance() -> None:
    sec("E) 事件研究显著性 — 重叠窗口 + 移动块自助法(校正自相关)")
    rng = random.Random(20261023)
    for tag in (MAIN, "H00922", "H00300"):
        bars = bars_of(tag)
        closes = [b["close"] for b in bars]
        n = len(bars)
        ma = ma_series(closes, 250)
        ev, last = [], -(10**9)
        for i in range(250, n - 1):
            if ma[i] and ma[i - 1] and closes[i] < ma[i] and closes[i - 1] >= ma[i - 1] and i - last >= 60:
                ev.append(i)
                last = i
        print(f"\n  【{tag} {name_of(tag)}】 事件 {len(ev)} 个")
        for h in (20, 60, 250):
            obs = [closes[i + 1 + h] / bars[i + 1]["open"] - 1 for i in ev if i + 1 + h < n]
            if len(obs) < 5:
                print(f"    T+{h}: 样本不足")
                continue
            mu_ev = sum(obs) / len(obs)
            # 无条件分布: 所有可计算的日子
            uncond = [closes[i + 1 + h] / bars[i + 1]["open"] - 1 for i in range(250, n - 1 - h)]
            mu_un = sum(uncond) / len(uncond)
            # 移动块自助法: 从无条件的"日收益"序列重采样构造 h 日收益(块长=h, 保留自相关)
            rets = [closes[i] / closes[i - 1] - 1 for i in range(251, n)]
            B, means = 2000, []
            k = len(obs)
            blk = max(h, 20)
            for _ in range(B):
                paths = []
                for _j in range(k):
                    acc = 1.0
                    got = 0
                    while got < h:
                        s = rng.randrange(0, max(1, len(rets) - blk))
                        take = min(blk, h - got)
                        for r in rets[s : s + take]:
                            acc *= 1 + r
                        got += take
                    paths.append(acc - 1)
                means.append(sum(paths) / len(paths))
            means.sort()
            lo, hi = means[int(0.025 * B)], means[int(0.975 * B)]
            p = sum(1 for x in means if x >= mu_ev) / B
            print(
                f"    T+{h:<4} 事件均值{mu_ev * 100:+7.2f}% (n={k}) | 无条件均值{mu_un * 100:+7.2f}% | "
                f"自助95%区间[{lo * 100:+.2f}%,{hi * 100:+.2f}%] | 单侧p={p:.3f} "
                f"{'→ 不显著' if p > 0.05 else '→ 显著'}"
            )


# ---------------------------------------------------------------- F 估值门控
def pe_gate_map(bars: list[dict], min_hist: int = 250) -> dict[str, float]:
    """as-of 扩张窗口 PE 分位数(严格只用当日及以前数据, 无未来函数)。"""
    out: dict[str, float] = {}
    hist: list[float] = []
    for b in bars:
        pe = b.get("pe")
        if pe is None:
            continue
        if len(hist) >= min_hist:
            out[b["date"]] = sum(1 for x in hist if x <= pe) / len(hist)
        hist.append(pe)
    return out


def valuation_gate() -> None:
    sec("F) 估值门控变体 — 仅在指数 PE 处于 as-of 低分位时才允许'跌破年线买入'")
    print("  说明: PE 来自中证指数官网当日发布值(2011-06/2012-06 起有数据), 分位数用扩张窗口,")
    print("        严格 as-of, 无未来函数; 门控只影响入场, 出场规则不变。")
    for tag in (MAIN, "H00922", "H00300"):
        bars = bars_of(tag)
        gm = pe_gate_map(bars)
        if not gm:
            print(f"\n  {tag}: 无 PE 数据")
            continue
        first_pe = min(gm)
        print(f"\n  【{tag} {name_of(tag)}】 PE分位可用区间 {first_pe}~{max(gm)} ({len(gm)}日)")
        for exit_lab, cfg in [
            ("对称回穿MA250", Cfg(exit_rule="ma_cross_up", exit_ma=250)),
            ("止盈+10%+硬止损15%", Cfg(exit_rule="target", target=0.10, hard_stop=0.15)),
        ]:
            print(f"    出场={exit_lab}")
            print("    " + header())
            sub = [b for b in bars if b["date"] >= first_pe]
            print("    " + bh_row(run(tag, sub, replace(cfg, cost=0.0003))))
            print("    " + "-" * 100)
            for gmax, lab in [
                (None, "无门控(全部信号)"),
                (0.5, "PE分位≤50%"),
                (0.3, "PE分位≤30%"),
                (0.15, "PE分位≤15%"),
            ]:
                c = replace(cfg, cost=0.0003, start=first_pe)
                if gmax is not None:
                    c = replace(c, gate_map=gm, gate_max=gmax)
                print("    " + row(lab, run(tag, bars, c).metrics()))


def main() -> None:
    print("=" * 104)
    print("第二轮对抗性测试: 样本外验证 / 显著性 / 建设性变体")
    print("=" * 104)
    out_of_sample()
    target_stop_grid()
    signal_basis()
    win_rate_illusion()
    significance()
    valuation_gate()


if __name__ == "__main__":
    main()
