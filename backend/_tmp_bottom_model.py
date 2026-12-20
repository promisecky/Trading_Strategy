from __future__ import annotations

import json
import os

from _tmp_bottom_cross import CACHE, CACHE_DIR, fetch_csindex_full

TDY = 243.5


# ---------------------------------------------------------------- fetch extras
def load_extra() -> dict:
    pf = f"{CACHE_DIR}/extra_v2.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return json.load(f)
    with open(CACHE, encoding="utf-8") as input_file:
        base = json.load(input_file)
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
    rows: list[dict] = []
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
    except Exception as ex:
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


def run2(
    dates,
    eq,
    bond,
    below,
    entries,
    rule,
    *,
    lag=1,
    start=None,
    alloc=1 / 3,
    above_run=None,
    gap=20,
    idle="bond",
    R=None,
    pe_pct=None,
    r_pct=None,
    thr=None,
    pctl=None,
    pe_thr=None,
    or_exit=False,
):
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
                        if pctl is not None and r_pct is not None and r_pct[i] is not None and r_pct[i] >= pctl:
                            hit = True
                        if pe_thr is not None and pe_pct is not None and pe_pct[i] is not None and pe_pct[i] >= pe_thr:
                            hit = True
                    sell = hit or (or_exit and above_run[i] >= gap)
            if sell:
                cash += p["units"] * eq[i]
                trades.append(
                    {
                        "sig": p["sig_date"],
                        "in": p["entry_date"],
                        "out": dates[i],
                        "ret": (eq[i] / p["entry"] - 1) * 100,
                    }
                )
            else:
                keep.append(p)
        positions = keep
        while pi < len(pending) and pending[pi][0] == i:
            _, si = pending[pi]
            pi += 1
            invest = min(eqv_at(i) * alloc, cash)
            if invest > 1e-9:
                cash -= invest
                positions.append(
                    {
                        "units": invest / eq[i],
                        "entry": eq[i],
                        "entry_i": i,
                        "sig_date": dates[si],
                        "entry_date": dates[i],
                    }
                )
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
    return (
        {
            "total": (final - 1) * 100,
            "cagr": (final ** (1 / yrs) - 1) * 100,
            "sharpe": (mean - daily_r) / vd * TDY**0.5 if vd > 0 else 0,
            "mdd": mdd * 100,
            "rounds": len(trades),
            "win": wins / len(trades) * 100 if trades else 0,
        },
        trades,
        curve,
    )


def show(tag, m):
    print(
        f"  {tag:<34} 累计{m['total']:>8.1f}% 年化{m['cagr']:>6.2f}% 夏普{m['sharpe']:>5.2f} "
        f"回撤{m['mdd']:>7.1f}% 往返{m['rounds']:>3} 胜率{m['win']:>5.1f}%"
    )


# ---------------------------------------------------------------- main
