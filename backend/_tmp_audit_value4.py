"""对抗性审计 round4: 独立源交叉验证仿射口径 / 511880 计息压缩 / 今日信号口径差异。"""

import os
import pickle
import sys
from collections import defaultdict

os.environ["VALUE_NO_PREWARM"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from base.config import DB_PATH
from value import store
from value.backtest import run_backtest
from value.config import (
    IDLE_FUND_CODE,
    IDLE_YIELD_PCT,
    MAX_SLOTS,
)
from value.engine import activity_series, bias_series, buy_signals, cooldown_active, sell_signals, z_series
from value.kline_view import KlineView

P = print

# ---- 1. 独立源(新浪)交叉验证 000895 2017-01-17/18 收益 ----
P("=" * 70)
P("1. 独立源交叉验证: 000895 2017-01-17/18 (该两日无除权事件)")
try:
    import akshare as ak

    df = ak.stock_zh_a_daily(symbol="sz000895", start_date="20170110", end_date="20170125", adjust="hfq")
    dr = ak.stock_zh_a_daily(symbol="sz000895", start_date="20170110", end_date="20170125", adjust="")
    df = df.assign(date=df["date"].astype(str)).set_index("date")
    dr = dr.assign(date=dr["date"].astype(str)).set_index("date")
    dh = df["close"]
    drw = dr["close"]
    for d0, d1 in (("2017-01-17", "2017-01-18"), ("2017-01-16", "2017-01-17")):
        P(
            f"   {d1}: 新浪raw收益={(drw[d1] / drw[d0] - 1) * 100:+.2f}% 新浪hfq收益={(dh[d1] / dh[d0] - 1) * 100:+.2f}% "
            f"(本库 raw={(store.get_kline('000895')[d1]['close'] / store.get_kline('000895')[d0]['close'] - 1) * 100:+.2f}% "
            f"hfq={(store.get_kline('000895')[d1]['aclose'] / store.get_kline('000895')[d0]['aclose'] - 1) * 100:+.2f}%)"
        )
except Exception as e:
    P(f"   新浪源获取失败: {type(e).__name__} {e}")

# ---- 2. 511880 计息口径 ----
P("=" * 70)
P("2. 闲钱基金 511880: 库内 hfq 收盘比累计 vs RAW+分红 真实全收益 (近250交易日)")
with open(DB_PATH.parent / "value_inputs.pkl", "rb") as f:
    inp = pickle.load(f)["data"]
kl = inp["kline"][IDLE_FUND_CODE]
ds = list(kl)
snap = store.get_snapshot(IDLE_FUND_CODE) or {}
P(f"   511880 分红表记录数 = {len(snap.get('dividends', []))} (0=TR列仅等于RAW, 不可用)")
exd: defaultdict[str, float] = defaultdict(float)
for d in snap.get("dividends", []):
    if d.get("ex_date") and (d.get("dps") or 0) > 0:
        exd[d["ex_date"]] += d["dps"]
seg = ds[-251:]
hfq_cum = raw_cum = 1.0
tr_cum = 1.0
for i in range(1, len(seg)):
    a0, a1 = kl[seg[i - 1]], kl[seg[i]]
    hfq_cum *= a1["aclose"] / a0["aclose"]
    raw_cum *= a1["close"] / a0["close"]
    dps = exd.get(seg[i], 0.0)
    tr_cum *= (a1["close"] + dps) / a0["close"] if a0["close"] else 1
P(f"   hfq比累计={hfq_cum:.4f}  RAW比累计={raw_cum:.4f}  RAW+分红累计={tr_cum:.4f}")
P(
    f"   年化: hfq口径={((hfq_cum) ** (252 / 250) - 1) * 100:.2f}%  真实全收益={((tr_cum) ** (252 / 250) - 1) * 100:.2f}%  (分红表完整度影响后者)"
)

# ---- 3. 今日信号: 生产仿射空间 vs TR 空间 ----
P("=" * 70)
P("3. 今日(末日)实盘信号: 生产仿射空间 vs 红利再投资TR空间")
dates, kline, snaps = inp["dates"], inp["kline"], inp["snapshots"]
idle_close = {d: r["aclose"] for d, r in kline.get(IDLE_FUND_CODE, {}).items() if r.get("aclose")}
new_kline = {}
for c, klv in kline.items():
    dsc = list(klv)
    import numpy as np

    arr = np.empty((len(dsc), 8))
    ex: defaultdict[str, float] = defaultdict(float)
    for d in snaps.get(c, {}).get("dividends", []):
        if d.get("ex_date") and (d.get("dps") or 0) > 0:
            ex[d["ex_date"]] += d["dps"]
    F = 1.0
    for i, d in enumerate(dsc):
        row = klv[d]
        if i > 0 and d in ex and klv[dsc[i - 1]]["close"] > 0:
            F *= 1 + ex[d] / klv[dsc[i - 1]]["close"]
        arr[i] = [
            row["open"],
            row["close"],
            row["high"],
            row["low"],
            row["open"] * F,
            row["close"] * F,
            row["high"] * F,
            row["low"] * F,
        ]
    new_kline[c] = KlineView(dsc, arr)


def signals_of(space):
    res = run_backtest(
        dates, space, snaps, inp["pe"], IDLE_YIELD_PCT, idle_close=idle_close or None, start="2018-01-01"
    )
    last = res["history"][-1]["date"]
    idx = len(dates) - 1 - dates[::-1].index(last)
    fin = res["final"]
    pool_codes = {p["code"] for p in fin["pool"]}
    quotes = {}
    for c in pool_codes | set(fin["positions"]):
        row = space[c].get(last)
        if row is None or not row.get("aclose"):
            continue
        cfa, rng, pra = [], [], []
        la = None
        for d in dates:
            r = space[c].get(d)
            pra.append(la)
            if r is not None and r.get("aclose"):
                la = r["aclose"]
                rng.append((r["ahigh"] - r["alow"]) / r["aclose"] if r.get("ahigh") else None)
            else:
                rng.append(None)
            cfa.append(la)
        b = bias_series(cfa)
        z = z_series(b)
        act = activity_series(rng)
        quotes[c] = {
            "code": c,
            "close": row["aclose"],
            "prev_close": pra[idx],
            "bias": b[idx],
            "z": z[idx],
            "act": act[idx],
            "pe_ttm": inp["pe"].get(c, {}).get(last),
            "industry": snaps.get(c, {}).get("industry", ""),
        }
    sells = sell_signals(fin["positions"], quotes)
    free = MAX_SLOTS - len(fin["positions"]) + len(sells)
    cd = {c for c in fin["cooldown_until"] if cooldown_active(fin["cooldown_until"], c, idx)}
    cands = [
        q
        for c, q in quotes.items()
        if c in pool_codes and c not in fin["positions"] and q.get("prev_close") is not None
    ]
    buys = buy_signals(cands, free, cd)
    return sells, buys, quotes


so, bo, qo = signals_of(kline)
sn_, bn_, qn = signals_of(new_kline)
P(f"   生产空间: 卖={[s['code'] for s in so]} 买={[(b['code'], b['kind']) for b in bo]}")
P(f"   TR空间  : 卖={[s['code'] for s in sn_]} 买={[(b['code'], b['kind']) for b in bn_]}")
diff = [c for c in qo if qn.get(c) and qo[c]["bias"] and qn[c]["bias"] and abs(qo[c]["bias"] - qn[c]["bias"]) > 0.02]
P(f"   bias 差异>0.02 的池内/持仓股: {[(c, round(qo[c]['bias'], 3), round(qn[c]['bias'], 3)) for c in diff]}")
P("=" * 70)
