# mypy: ignore-errors
"""寻底 v2c: PE 滚动10年分位的公平测试(独立策略/混合卖点/买门控)。"""

from __future__ import annotations

import bisect
import json
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tmp_bottom_cross import CACHE, build_norm, detect_episodes
from _tmp_bottom_v2 import load_extra, run2, show

WIN = 2500  # 滚动10年交易日窗


def pe_pct_roll(dates, pe_map, win=WIN):
    out = []
    dq: deque = deque()
    last_pe = None
    for d in dates:
        pe = pe_map.get(d, last_pe)
        if pe is not None:
            last_pe = pe
        if last_pe is None:
            out.append(None)
            continue
        if len(dq) >= win:
            old = dq.popleft()
        else:
            old = None
        # 分位: 窗内 <= last_pe 的占比; 用有序结构维护
        out.append(None)  # 占位, 下面统一算
        dq.append(last_pe)
    # 重算: 简单 O(n·win) 太慢 → 用 bisect 有序表滑动
    out = []
    ordered: list[float] = []
    dq = deque()
    last_pe = None
    for d in dates:
        pe = pe_map.get(d, last_pe)
        if pe is not None:
            last_pe = pe
        if last_pe is None:
            out.append(None)
            continue
        dq.append(last_pe)
        bisect.insort(ordered, last_pe)
        if len(dq) > win:
            old = dq.popleft()
            j = bisect.bisect_left(ordered, old)
            ordered.pop(j)
        if len(ordered) < 500:
            out.append(None)
        else:
            out.append(bisect.bisect_left(ordered, last_pe) / len(ordered) * 100)
    return out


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
    pe_map = {x["date"]: x["pe"] for x in extra["pe300"]}
    pep = pe_pct_roll(dates, pe_map)
    last = dates[-1]
    win10 = f"{int(last[:4]) - 10}{last[4:]}"
    vals = [p for p in pep if p is not None]
    print(
        f"PE滚动10年分位: 覆盖 {len(vals)}/{len(dates)} 天; 近10年min/med/max = "
        f"{min(p for p, d in zip(pep, dates) if p is not None and d >= win10):.0f}/"
        f"{sorted(p for p, d in zip(pep, dates) if p is not None and d >= win10)[len(vals) // 2]:.0f}/"
        f"{max(p for p, d in zip(pep, dates) if p is not None and d >= win10):.0f}"
    )

    # PE 状态区: roll分位<=25 为低估区, gap=60 合并
    pe_state = [p is not None and p <= 25 for p in pep]
    eps_pe, tr_pe = [], []
    i, n = 0, len(dates)
    while i < n:
        if pe_state[i]:
            j = i
            while j < n and pe_state[j]:
                j += 1
            seg, trs = j - 1, [i]
            k, gap_run = j, 0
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
            tr_pe.extend(trs)
            i = k + 1
        else:
            i += 1
    print(f"PE<=25 区: {[(dates[s], dates[e], len(t)) for s, e, t in eps_pe]}")

    ar_pe = []
    r = 0
    for s in pe_state:
        r = 0 if s else r + 1
        ar_pe.append(r)

    print("\n== PE滚动分位独立策略 (PE区买入, PE分位>=阈值卖) ==")
    for sell_pe in (75, 85, 95):
        for tag, st in (("近10年", win10), ("全期", dates[0])):
            m, _tr, _ = run2(
                dates,
                eq,
                bond,
                below,
                tr_pe,
                start=st,
                above_run=ar_pe,
                gap=10**9,
                rule="PE_PCTL",
                pe_thr=sell_pe,
                R=R,
                pe_pct=pep,
            )
            show(f"PE区买+PE>={sell_pe}卖 ({tag})", m)

    print("\n== 混合: 交叉区买入, 卖点=区结束 or PE滚动分位阈值 ==")
    for sell_pe in (85, 95):
        for tag, st in (("近10年", win10), ("全期", dates[0])):
            m, _, _ = run2(
                dates,
                eq,
                bond,
                below,
                tranches,
                start=st,
                above_run=above_run,
                rule="MIX",
                pe_thr=sell_pe,
                or_exit=True,
                R=R,
                pe_pct=pep,
            )
            show(f"交叉买+PE>={sell_pe}或区结束 ({tag})", m)

    print("\n== 混合: 交叉区+跌5%加仓, 卖点=区结束 or PE滚动>=85 ==")
    ents = []
    for st_i, en_i, _t in episodes:
        last_px = eq[st_i]
        ents.append(st_i)
        for k in range(st_i + 1, en_i + 1):
            if below[k] and eq[k] <= last_px * 0.95:
                ents.append(k)
                last_px = eq[k]
    for tag, st in (("近10年", win10), ("全期", dates[0])):
        m, _, _ = run2(
            dates,
            eq,
            bond,
            below,
            ents,
            start=st,
            above_run=above_run,
            rule="MIX",
            pe_thr=85,
            or_exit=True,
            R=R,
            pe_pct=pep,
        )
        show(f"跌5%加仓+PE85或区结束 ({tag})", m)
        m, _, _ = run2(
            dates, eq, bond, below, ents, start=st, above_run=above_run, rule="EXIT_EPISODE", R=R, pe_pct=pep
        )
        show(f"跌5%加仓+v1区结束 ({tag}) 对照", m)


if __name__ == "__main__":
    main()
