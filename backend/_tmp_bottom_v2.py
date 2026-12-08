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
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tmp_bottom_cross import CACHE, CACHE_DIR, build_norm, detect_episodes, fetch_csindex_full  # noqa: E402

TDY = 243.5


# ---------------------------------------------------------------- fetch extras
def load_extra() -> dict:
    pf = f"{CACHE_DIR}/extra_v2.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return json.load(f)
    base = json.load(open(CACHE, encoding="utf-8"))
    cal = {r["date"] for r in base["h00300"]}
    out = {}
    for code in ("H00905", "H00016"):
        rows = fetch_csindex_full(code, 2005)
        rows = [r for r in rows if r["date"] in cal and r.get("close")]
        out[code] = rows
        print(f"  [extra] {code}: {len(rows)} 行 {rows[0]['date']}~{rows[-1]['date']}")
    pe = fetch_pe300()
    out["pe300"] = pe
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(out, f)
    return out


def fetch_pe300() -> list[dict]:
    pf = f"{CACHE_DIR}/pe300.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return json.load(f)
    rows = None
    try:
        import akshare as ak

        df = ak.stock_zh_index_value_csindex(symbol="H00300")
        cols = [c.lower() for c in df.columns]
        print("  [pe] csindex value cols:", list(df.columns))
        rows = []
        for _, r in df.iterrows():
            d = str(r.iloc[0])[:10]
            pe = None
            for c in ("pe1", "pe_ttm", "pettm"):
                if c in cols:
                    try:
                        pe = float(r[df.columns[cols.index(c)]])
                    except (TypeError, ValueError):
                        pe = None
                    break
            if pe:
                rows.append({"date": d, "pe": pe})
    except Exception as ex:  # noqa: BLE001
        print(f"  [pe] csindex 失败: {ex}")
    if not rows:
        import akshare as ak

        df = ak.stock_index_pe_lg(symbol="沪深300")
        print("  [pe] legulegu cols:", list(df.columns))
        col = "滚动市盈率" if "滚动市盈率" in df.columns else df.columns[-1]
        rows = []
        for _, r in df.iterrows():
            d = str(r["日期"])[:10]
            try:
                rows.append({"date": d, "pe": float(r[col])})
            except (TypeError, ValueError):
                continue
    rows = sorted(rows, key=lambda x: x["date"])
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    print(f"  [pe] 300PE: {len(rows)} 行 {rows[0]['date']}~{rows[-1]['date']}")
    return rows


# ---------------------------------------------------------------- helpers
def pct_of(hist: list[float], v: float) -> float:
    """expanding 分位(as-of): hist 中 <=v 的占比。"""
    lo = sum(1 for x in hist if x <= v)
    return lo / len(hist) * 100


def pe_pct_series(dates: list[str], pe_map: dict[str, float]) -> list[float | None]:
    """逐日 PE 的 expanding 分位(仅用当日及之前 PE, 防前视)。"""
    out: list[float | None] = []
    hist: list[float] = []
    last_pe = None
    for d in dates:
        pe = pe_map.get(d, last_pe)
        if pe is not None:
            last_pe = pe
        if last_pe is None or len(hist) < 250:
            out.append(None)
            if last_pe is not None:
                hist.append(last_pe)
            continue
        out.append(pct_of(hist, last_pe))
        hist.append(last_pe)
    return out


def run2(dates, eq, bond, below, entries, rule, *, lag=1, start=None, alloc=1 / 3,
         above_run=None, gap=20, idle="bond", R=None, pe_pct=None, r_pct=None,
         thr=None, pctl=None, pe_thr=None, or_exit=False):
    """扩展回测: rule 卖出条件:
      EXIT_EPISODE / R_THR(R>=thr) / R_PCTL(R>=expanding分位pctl) / PE_PCTL(pe_pct>=pe_thr)
      or_exit=True 时与 EXIT_EPISODE 取"先触发者"。"""
    n = len(dates)
    idx0 = next((i for i, d in enumerate(dates) if d >= start), n) if start else 0
    daily_r = 0.02 / TDY
    cash, positions, trades, curve = 1.0, [], [], []

    def eqv_at(i):
        return cash + sum(p["units"] * eq[i] for p in positions)

    pending = sorted((si + lag, si) for si in entries if si + lag < n and si + lag >= idx0)
    pi = 0
    for i in range(idx0, n):
        keep = []
        for p in positions:
            sell = False
            if i > p["entry_i"]:
                if rule == "EXIT_EPISODE":
                    sell = above_run[i] >= gap
                elif rule == "HOLD500":
                    sell = i >= p["entry_i"] + 500
                else:
                    hit = False
                    if rule in ("R_THR", "R_PCTL", "PE_PCTL", "MIX"):
                        if thr is not None and R is not None and R[i] >= thr:
                            hit = True
                        if pctl is not None and r_pct is not None and r_pct[i] is not None:
                            if r_pct[i] >= pctl:
                                hit = True
                        if pe_thr is not None and pe_pct is not None and pe_pct[i] is not None:
                            if pe_pct[i] >= pe_thr:
                                hit = True
                    sell = hit or (or_exit and above_run[i] >= gap)
            if sell:
                cash += p["units"] * eq[i]
                trades.append({"sig": p["sig_date"], "in": p["entry_date"], "out": dates[i],
                               "ret": (eq[i] / p["entry"] - 1) * 100})
            else:
                keep.append(p)
        positions = keep
        while pi < len(pending) and pending[pi][0] == i:
            _, si = pending[pi]
            pi += 1
            invest = min(eqv_at(i) * alloc, cash)
            if invest > 1e-9:
                cash -= invest
                positions.append({"units": invest / eq[i], "entry": eq[i], "entry_i": i,
                                  "sig_date": dates[si], "entry_date": dates[i]})
        if i > idx0:
            cash *= (bond[i] / bond[i - 1]) if idle == "bond" else (1 + daily_r)
        curve.append((dates[i], eqv_at(i)))
    if not curve:
        return {"cagr": 0, "mdd": 0, "sharpe": 0, "rounds": 0, "win": 0, "total": 0}, [], []
    final = curve[-1][1]
    yrs = len(curve) / TDY
    rets = [curve[k][1] / curve[k - 1][1] - 1 for k in range(1, len(curve))]
    mean = sum(rets) / len(rets)
    vd = (sum((r - mean) ** 2 for r in rets) / len(rets)) ** 0.5
    peak, mdd = curve[0][1], 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    wins = sum(1 for t in trades if t["ret"] > 0)
    return {"total": (final - 1) * 100, "cagr": (final ** (1 / yrs) - 1) * 100,
            "sharpe": (mean - daily_r) / vd * TDY ** 0.5 if vd > 0 else 0,
            "mdd": mdd * 100, "rounds": len(trades), "win": wins / len(trades) * 100 if trades else 0}, trades, curve


def show(tag, m):
    print(f"  {tag:<34} 累计{m['total']:>8.1f}% 年化{m['cagr']:>6.2f}% 夏普{m['sharpe']:>5.2f} "
          f"回撤{m['mdd']:>7.1f}% 往返{m['rounds']:>3} 胜率{m['win']:>5.1f}%")


# ---------------------------------------------------------------- main
def main():
    base = json.load(open(CACHE, encoding="utf-8"))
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
    ep_starts = [tr[0] for _, _, tr in episodes]

    print("\n== Q1 卖点原理: v1 区结束卖点捕获了什么, 错过了什么 ==")
    print("  比率R=归一300TR/归一债基; 全期分位:",
          {p: round(sorted(R)[int(len(R) * p / 100)], 3) for p in (10, 25, 50, 75, 90)})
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
        mx = max(R[st:min(st + 500, len(R))])
        mx_i = st + R[st:min(st + 500, len(R))].index(mx)
        f = lambda x: "   n/a" if x is None else f"{x:6.2f}"  # noqa: E731
        print(f"  {dates[st]}  {R[st]:5.2f}  {dates[sell_i] if sell_i else '-'}  "
              f"{f(R[sell_i]) if sell_i else '   n/a'} {f(r250)} {f(r500)}  {mx:5.2f}({dates[mx_i]})")

    print("\n== Q2 卖点对照 (买=区内全部加仓点, 底仓=二级债基) ==")
    print("  [近10年]")
    cfgs = [
        ("v1 区结束卖", dict(rule="EXIT_EPISODE")),
        ("R>=1.15 卖", dict(rule="R_THR", thr=1.15)),
        ("R>=1.25 卖", dict(rule="R_THR", thr=1.25)),
        ("R>=1.35 卖", dict(rule="R_THR", thr=1.35)),
        ("R>=exp85分位 卖", dict(rule="R_PCTL", pctl=85)),
        ("R>=exp95分位 卖", dict(rule="R_PCTL", pctl=95)),
        ("PE分位>=80 卖", dict(rule="PE_PCTL", pe_thr=80)),
        ("PE分位>=90 卖", dict(rule="PE_PCTL", pe_thr=90)),
        ("R>=1.25 或 区结束", dict(rule="MIX", thr=1.25, or_exit=True)),
        ("PE>=80 或 区结束", dict(rule="MIX", pe_thr=80, or_exit=True)),
        ("持有500日", dict(rule="HOLD500")),
    ]
    for tag, kw in cfgs:
        m, _, _ = run2(dates, eq, bond, below, tranches, start=win10,
                       above_run=above_run, R=R, pe_pct=pe_pct, r_pct=r_pct, **kw)
        show(tag, m)
    print("  [全期2007起]")
    for tag, kw in cfgs:
        m, _, _ = run2(dates, eq, bond, below, tranches, start=dates[0],
                       above_run=above_run, R=R, pe_pct=pe_pct, r_pct=r_pct, **kw)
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
        for sell_tag, kw in (("v1卖", dict(rule="EXIT_EPISODE")), ("R1.25卖", dict(rule="R_THR", thr=1.25))):
            m, _, _ = run2(dates, eq, bond, below, ents, start=win10, above_run=above_run,
                           R=R, pe_pct=pe_pct, r_pct=r_pct, **kw)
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
        for sell_tag, kw in (("v1卖", dict(rule="EXIT_EPISODE")), ("R1.25卖", dict(rule="R_THR", thr=1.25))):
            m, _, _ = run2(dates, ser, bond, below, tranches, start=win10, above_run=above_run,
                           R=R, pe_pct=pe_pct, r_pct=r_pct, **kw)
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
        return run2(dates, eq, bond, below, ents, start=start, above_run=ar_pe, gap=10 ** 9,
                    rule="PE_PCTL", pe_thr=sell_pe, R=R, pe_pct=pe_pct, r_pct=r_pct)

    for sell_pe in (70, 80, 90):
        show(f"PE区买入 + PE>={sell_pe}卖 (近10年)", run_pe(tr_pe, sell_pe, win10)[0])
        show(f"PE区买入 + PE>={sell_pe}卖 (全期)", run_pe(tr_pe, sell_pe, dates[0])[0])


if __name__ == "__main__":
    main()
