# mypy: ignore-errors
"""寻底策略 v2 实验: 卖点原理分析 + 加仓/减仓点/标的/PE 四组对照。

问题驱动:
  Q1 该指标本质上在找什么卖点? 当前 v1 卖点(区结束=站回债线20天)捕获的是什么?
  Q2 基于原理(相对累计收益的极端负偏离=绝望底)的对称卖点=极端正偏离(狂热),
     候选: 比率阈值 / 比率历史分位 / 300 PE 分位。
  Q3 标的: 300全收益(=300ETF净值口径) vs 中证500全收益 vs 上证50全收益。
  Q4 买卖点改用 300 PE 分位(单独或混合)是否更好。
独立实验脚本, 不碰生产代码。
"""

from __future__ import annotations

import json
import os
import sys

from _tmp_bottom_model import TDY, fetch_pe300, load_extra, pct_of, pe_pct_series, run2, show

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tmp_bottom_cross import CACHE, build_norm, detect_episodes


def main():
    with open(CACHE, encoding="utf-8") as input_file:
        base = json.load(input_file)
    extra = load_extra()
    dates, eq, bond = build_norm(base, "2006-12-29")
    below = [e < b for e, b in zip(eq, bond)]
    above_run = []
    r = 0
    for b in below:
        r = 0 if b else r + 1
        above_run.append(r)
    episodes, _bl, tranches = detect_episodes(dates, eq, bond, confirm=3, gap=20)
    R = [e / b for e, b in zip(eq, bond)]
    # R 的 expanding 分位(as-of, bisect 维护有序表 O(n log n))
    import bisect

    _sorted: list[float] = []
    r_pct: list[float | None] = []
    for v in R:
        if len(_sorted) < 250:
            r_pct.append(None)
        else:
            r_pct.append(bisect.bisect_left(_sorted, v) / len(_sorted) * 100)
        bisect.insort(_sorted, v)
    pe_map = {x["date"]: x["pe"] for x in extra["pe300"]}
    pe_pct = pe_pct_series(dates, pe_map)
    last = dates[-1]
    win10 = f"{int(last[:4]) - 10}{last[4:]}"

    print("\n== Q1 卖点原理: v1 区结束卖点捕获了什么, 错过了什么 ==")
    print(
        "  比率R=归一300TR/归一债基; 全期分位:",
        {p: round(sorted(R)[int(len(R) * p / 100)], 3) for p in (10, 25, 50, 75, 90)},
    )
    print("  区起        入R    v1卖日      卖R   +250dR  +500dR  500d内maxR(max日)")
    for st, en, tr in episodes:
        # v1 卖日: above_run 首次>=gap 且 > 区首确认日
        sell_i = None
        for k in range(tr[0] + 1, len(dates)):
            if above_run[k] >= 20:
                sell_i = k
                break
        r250 = R[st + 250] if st + 250 < len(R) else None
        r500 = R[st + 500] if st + 500 < len(R) else None
        mx = max(R[st : min(st + 500, len(R))])
        mx_i = st + R[st : min(st + 500, len(R))].index(mx)
        f = lambda x: "   n/a" if x is None else f"{x:6.2f}"
        print(
            f"  {dates[st]}  {R[st]:5.2f}  {dates[sell_i] if sell_i else '-'}  "
            f"{f(R[sell_i]) if sell_i else '   n/a'} {f(r250)} {f(r500)}  {mx:5.2f}({dates[mx_i]})"
        )

    print("\n== Q2 卖点对照 (买=区内全部加仓点, 底仓=二级债基) ==")
    print("  [近10年]")
    cfgs = [
        ("v1 区结束卖", {"rule": "EXIT_EPISODE"}),
        ("R>=1.15 卖", {"rule": "R_THR", "thr": 1.15}),
        ("R>=1.25 卖", {"rule": "R_THR", "thr": 1.25}),
        ("R>=1.35 卖", {"rule": "R_THR", "thr": 1.35}),
        ("R>=exp85分位 卖", {"rule": "R_PCTL", "pctl": 85}),
        ("R>=exp95分位 卖", {"rule": "R_PCTL", "pctl": 95}),
        ("PE分位>=80 卖", {"rule": "PE_PCTL", "pe_thr": 80}),
        ("PE分位>=90 卖", {"rule": "PE_PCTL", "pe_thr": 90}),
        ("R>=1.25 或 区结束", {"rule": "MIX", "thr": 1.25, "or_exit": True}),
        ("PE>=80 或 区结束", {"rule": "MIX", "pe_thr": 80, "or_exit": True}),
        ("持有500日", {"rule": "HOLD500"}),
    ]
    for tag, kw in cfgs:
        m, _, _ = run2(
            dates, eq, bond, below, tranches, start=win10, above_run=above_run, R=R, pe_pct=pe_pct, r_pct=r_pct, **kw
        )
        show(tag, m)
    print("  [全期2007起]")
    for tag, kw in cfgs:
        m, _, _ = run2(
            dates, eq, bond, below, tranches, start=dates[0], above_run=above_run, R=R, pe_pct=pe_pct, r_pct=r_pct, **kw
        )
        show(tag, m)

    print("\n== Q2b 加仓点对照 (卖=v1区结束 / R>=1.25) ==")

    def newlow_entries():
        out = []
        for st, en, tr in episodes:
            mn = eq[st]
            out.append(st)
            for k in range(st + 1, en + 1):
                if below[k] and eq[k] < mn - 1e-12:
                    out.append(k)
                    mn = eq[k]
        return out

    def step_entries(step=0.05):
        out = []
        for st, en, tr in episodes:
            last_px = eq[st]
            out.append(st)
            for k in range(st + 1, en + 1):
                if below[k] and eq[k] <= last_px * (1 - step):
                    out.append(k)
                    last_px = eq[k]
        return out

    gates = [
        ("全部重新跌破加仓", tranches),
        ("区新低加仓", newlow_entries()),
        ("每跌5%加仓", step_entries(0.05)),
        ("每跌8%加仓", step_entries(0.08)),
        ("PE<=40%才加仓", [t for t in tranches if pe_pct[t] is not None and pe_pct[t] <= 40]),
        ("PE<=30%才加仓", [t for t in tranches if pe_pct[t] is not None and pe_pct[t] <= 30]),
        ("R<=0.99才加仓", [t for t in tranches if R[t] <= 0.99]),
    ]
    for tag, ents in gates:
        for sell_tag, kw in (("v1卖", {"rule": "EXIT_EPISODE"}), ("R1.25卖", {"rule": "R_THR", "thr": 1.25})):
            m, _, _ = run2(
                dates, eq, bond, below, ents, start=win10, above_run=above_run, R=R, pe_pct=pe_pct, r_pct=r_pct, **kw
            )
            show(f"{tag} + {sell_tag}", m)

    print("\n== Q3 标的对照 (信号=300比率, 卖出=v1区结束) ==")
    inst = {"300全收益": eq}
    for code, label in (("H00905", "500全收益"), ("H00016", "50全收益")):
        m_ = {x["date"]: x["close"] for x in extra[code]}
        i0 = dates.index("2006-12-29")
        ser = [m_.get(d) for d in dates]
        if ser[0] is None or any(v is None for v in ser[:5]):
            print(f"  {label}: 数据缺失, 跳过")
            continue
        b0 = ser[i0]
        inst[label] = [v / b0 for v in ser]
    for label, ser in inst.items():
        for sell_tag, kw in (("v1卖", {"rule": "EXIT_EPISODE"}), ("R1.25卖", {"rule": "R_THR", "thr": 1.25})):
            m, _, _ = run2(
                dates,
                ser,
                bond,
                below,
                tranches,
                start=win10,
                above_run=above_run,
                R=R,
                pe_pct=pe_pct,
                r_pct=r_pct,
                **kw,
            )
            show(f"标的={label} + {sell_tag}", m)
    # 500 自身比率信号
    if "500全收益" in inst:
        ser = inst["500全收益"]
        below5 = [e < b for e, b in zip(ser, bond)]
        ar5 = []
        r = 0
        for b in below5:
            r = 0 if b else r + 1
            ar5.append(r)
        eps5, _, tr5 = detect_episodes(dates, ser, bond, confirm=3, gap=20)
        print(f"  (500自身比率信号: 区 {len(eps5)} 个, 加仓点 {len(tr5)} 个)")
        m, _, _ = run2(dates, ser, bond, below5, tr5, start=win10, above_run=ar5, rule="EXIT_EPISODE")
        show("信号+标的=500自身 + v1卖", m)

    print("\n== Q4 PE 分位独立策略 (PE<=30入/重新跌破加仓, >=阈值卖) ==")
    pe_state = [p is not None and p <= 30 for p in pe_pct]
    # PE 自己的区: 状态=pe_pct<=30, 合并 gap=60
    eps_pe = []
    i = 0
    n = len(dates)
    while i < n:
        if pe_state[i]:
            j = i
            while j < n and pe_state[j]:
                j += 1
            k = j
            gap_run = 0
            trs = [i]
            seg = j - 1
            while k < n:
                if pe_state[k]:
                    gap_run = 0
                    if k > 0 and not pe_state[k - 1]:
                        trs.append(k)
                    seg = k
                else:
                    gap_run += 1
                    if gap_run > 60:
                        break
                k += 1
            eps_pe.append((i, seg, trs))
            i = k + 1
        else:
            i += 1
    tr_pe = [t for _, _, trs in eps_pe for t in trs]
    print(f"  PE<=30 区 {len(eps_pe)} 个: {[(dates[s], dates[e]) for s, e, _ in eps_pe]}")
    ar_pe = []
    r = 0
    for s in pe_state:
        r = 0 if s else r + 1
        ar_pe.append(r)

    def run_pe(ents, sell_pe, start):
        return run2(
            dates,
            eq,
            bond,
            below,
            ents,
            start=start,
            above_run=ar_pe,
            gap=10**9,
            rule="PE_PCTL",
            pe_thr=sell_pe,
            R=R,
            pe_pct=pe_pct,
            r_pct=r_pct,
        )

    for sell_pe in (70, 80, 90):
        show(f"PE区买入 + PE>={sell_pe}卖 (近10年)", run_pe(tr_pe, sell_pe, win10)[0])
        show(f"PE区买入 + PE>={sell_pe}卖 (全期)", run_pe(tr_pe, sell_pe, dates[0])[0])


if __name__ == "__main__":
    main()

__all__ = ["TDY", "fetch_pe300", "pct_of"]
