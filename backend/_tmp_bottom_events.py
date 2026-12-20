from __future__ import annotations

import json
import os

from _tmp_bottom_data import CACHE_DIR


def validate(data: dict) -> None:
    tr, px, sw = data["h00300"], data["px000300"], data["sw807240"]
    print("\n== 数据验证 ==")
    print(f"H00300: {tr[0]['date']} ~ {tr[-1]['date']}  {len(tr)} 行")
    print(f"000300: {px[0]['date']} ~ {px[-1]['date']}  {len(px)} 行")
    print(f"SW807240: {sw[0]['date']} ~ {sw[-1]['date']}  {len(sw)} 行")

    # 1) 日期集合一致: H00300(官网) vs 000300(腾讯) 双源交叉
    d_tr = [r["date"] for r in tr]
    d_px = [r["date"] for r in px]
    print(
        f"[V1] H00300(官网)/000300(腾讯) 日期集合一致: {d_tr == d_px} "
        f"(差集 {len(set(d_tr) ^ set(d_px))} 天: {sorted(set(d_tr) ^ set(d_px))[:6]})"
    )

    # 2) 年度行数(交易日 240~245)
    from collections import Counter

    cy = Counter(d[:4] for d in d_tr)
    bad_y = {y: n for y, n in sorted(cy.items()) if not (235 <= n <= 245)}
    print(f"[V2] 年度交易日数异常(235~245外): {bad_y or '无'}")

    # 3) changePct 与 close 比值自洽(容差 0.02pp, 官方四舍五入2位)
    bad = 0
    for i in range(1, len(tr)):
        if tr[i]["close"] and tr[i - 1]["close"] and tr[i]["chg_pct"] is not None:
            calc = (tr[i]["close"] / tr[i - 1]["close"] - 1) * 100
            if abs(calc - tr[i]["chg_pct"]) > 0.02:
                bad += 1
                if bad <= 5:
                    print(f"    chg不一致 {tr[i]['date']} calc={calc:.3f} api={tr[i]['chg_pct']}")
    print(f"[V3] H00300 涨跌幅自洽: 不一致 {bad} 行")

    # 4) 全收益/价格指数比: 应单调不减(日增=当日分红再投资);
    #    双源价格有舍入/早期重建噪声, 故区分 >0.05% 的真实违反与噪声
    m = {r["date"]: r["close"] for r in px if r["close"]}
    ratio_prev, jumps, drops, hard = None, 0, 0, 0
    for r in tr:
        p = m.get(r["date"])
        if not p or not r["close"]:
            continue
        ratio = r["close"] / p
        if ratio_prev is not None:
            d = ratio / ratio_prev - 1
            if d < -1e-9:
                drops += 1
                if d < -0.0005:
                    hard += 1
                    print(f"    比率真实回落>0.05%: {r['date']} {d * 100:.3f}%")
            if d > 0.01:
                jumps += 1
                print(f"    分红尖峰>1%: {r['date']} {d * 100:.2f}%")
        ratio_prev = ratio
    print(
        f"[V4] TR/腾讯价格比: 噪声回落 {drops} 次(其中>0.05% 真实违反 {hard} 次), "
        f">1%尖峰 {jumps} 次, 累计比 {ratio_prev:.4f}"
    )
    # 4b) 2005-2006 用官网价格严格对照(缓存件 000300_2005/2006_v2 若存在)
    off = []
    for yy in (2005, 2006):
        pf = f"{CACHE_DIR}/000300_{yy}_v2.json"
        if os.path.exists(pf):
            with open(pf, encoding="utf-8") as f:
                off.extend(json.load(f))
    if off:
        om = {r["date"]: r["close"] for r in off if r.get("close")}
        rp, viol = None, 0
        for r in tr:
            p = om.get(r["date"])
            if not p or not r["close"]:
                continue
            ratio = r["close"] / p
            if rp is not None and ratio < rp - 1e-12:
                viol += 1
            rp = ratio
        print(f"[V4b] TR/官网价格比(2005-2006): 回落 {viol} 次 (应=0)")

    # 5) SW807240: 日期⊆官方日历; 缺口; markup 自洽
    cal = set(d_tr)
    outside = [r["date"] for r in sw if r["date"] not in cal]
    print(f"[V5] SW807240 非交易日行数: {len(outside)} {outside[:5]}")
    sw_idx = [r for r in sw if r["date"] in cal]
    posmap = {d: i for i, d in enumerate(d_tr)}
    order = [posmap[r["date"]] for r in sw_idx]
    gaps = [b - a for a, b in zip(order, order[1:]) if b - a > 1]
    from collections import Counter as C2

    gc = C2(gaps)
    print(f"[V6] SW807240 相对官方日历缺口(交易日): {dict(gc) or '无'}")
    badm = 0
    for i in range(1, len(sw)):
        calc = (sw[i]["close"] / sw[i - 1]["close"] - 1) * 100
        if abs(calc - sw[i]["chg_pct"]) > 0.02:
            badm += 1
    print(f"[V7] SW807240 markup自洽: 不一致 {badm} 行")

    # 6) 年度收益对照表(与公开二级债基均值 eyeball)
    print("[V8] 年度收益%:  H00300TR   SW807240")
    years = sorted({d[:4] for d in d_tr} | {r["date"][:4] for r in sw})
    trm = {r["date"]: r["close"] for r in tr}
    swm = {r["date"]: r["close"] for r in sw}
    for y in years:

        def yr_ret(m_: dict, yy: str) -> float | None:
            ds = sorted(d for d in m_ if d[:4] == yy)
            prev = sorted(d for d in m_ if d < f"{yy}-01-01")
            if not ds or not prev:
                return None
            return (m_[ds[-1]] / m_[prev[-1]] - 1) * 100

        a, b = yr_ret(trm, y), yr_ret(swm, y)
        sa = "     n/a" if a is None else f"{a:8.2f}"
        sb = "     n/a" if b is None else f"{b:8.2f}"
        print(f"     {y}: {sa} {sb}")


# ---------------------------------------------------------------- signal & backtest
TRADING_DAYS_PER_YEAR = 243.5
IDLE_YIELD = 0.02  # 空仓现金年化(货代代理)


def build_norm(data: dict, base: str, bond_key: str = "sw807240", drift: float = 0.0):
    """同基日归一化: eq=H00300, bond=代理线(可选年化漂移 drift 做敏感性)。
    返回 (dates, eq, bond) 仅含共同交易日且 >= base。"""
    trm = {r["date"]: r["close"] for r in data["h00300"]}
    bm = {r["date"]: r["close"] for r in data[bond_key]}
    dates = sorted(set(trm) & set(bm))
    dates = [d for d in dates if d >= base]
    i0 = dates.index(base) if base in dates else 0
    eb, bb = trm[dates[i0]], bm[dates[i0]]
    eq, bond = [], []
    for k, d in enumerate(dates):
        eq.append(trm[d] / eb)
        # 漂移敏感性: 给债线叠加 (1+drift)^(k/243.5)
        bond.append(bm[d] / bb * (1 + drift) ** (k / TRADING_DAYS_PER_YEAR))
    return dates, eq, bond


def detect_events(dates, eq, bond, confirm: int = 1):
    """跌破事件: below 状态由 False 翻 True 且持续 confirm 天;
    信号日=确认窗口末日(收盘可知), 返回信号日下标列表。"""
    below = [e < b for e, b in zip(eq, bond)]
    events = []
    i = 0
    n = len(dates)
    while i < n:
        if below[i]:
            j = i
            while j < n and below[j] and j - i < confirm:
                j += 1
            if j - i >= confirm:
                events.append(j - 1)
            # 跳过本次 below 区间, 避免重复计数
            while i < n and below[i]:
                i += 1
        else:
            i += 1
    return events, below


def detect_episodes(dates, eq, bond, confirm: int = 3, gap: int = 20):
    """底部区(episode): below 持续 confirm 天开启; 区内允许 ≤gap 天的
    短暂反弹(above 间隔)合并为同一区; above 连续 >gap 天则区结束。
    返回 (episodes, below, tranches): episodes=[(start_i, end_i, [tranche_sig_i...])],
    tranches=区内每次重新跌破的信号日(含区首, confirm 后)。"""
    below = [e < b for e, b in zip(eq, bond)]
    n = len(dates)
    episodes = []
    tranches = []
    i = 0
    while i < n:
        if below[i]:
            j = i
            while j < n and below[j] and j - i < confirm:
                j += 1
            if j - i < confirm:
                i = j
                continue
            start = i
            seg_end = j - 1
            tr = [j - 1]
            k = j
            above_run = 0
            while k < n:
                if below[k]:
                    above_run = 0

                    # 重新跌破(确认1天: 当日 below 且前日 above)才计 tranche
                    if (not tr or tr[-1] != k) and k > 0 and not below[k - 1]:
                        tr.append(k)
                    seg_end = k
                else:
                    above_run += 1
                    if above_run > gap:
                        break
                k += 1
            episodes.append((start, seg_end, tr))
            tranches.extend(tr)
            i = k + 1
        else:
            i += 1
    return episodes, below, tranches
