"""对抗性审计 round3: 仿射 hfq(分红持现口径) vs 乘除红利再投资 TR 的反事实回测对比。"""

import os
import pickle
import sys
from collections import defaultdict

import numpy as np

os.environ["VALUE_NO_PREWARM"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from base.config import DB_PATH
from value import store
from value.backtest import run_backtest
from value.config import IDLE_FUND_CODE, IDLE_YIELD_PCT
from value.engine import bias_series
from value.kline_view import KlineView

P = print
with open(DB_PATH.parent / "value_inputs.pkl", "rb") as f:
    inp = pickle.load(f)["data"]
dates, kline, snaps = inp["dates"], inp["kline"], inp["snapshots"]
idle_close = {d: r["aclose"] for d, r in kline.get(IDLE_FUND_CODE, {}).items() if r.get("aclose")}

# ---- 1. 近250日收益压缩系数 k = hfq_ret/raw_ret (非除权日) ----
P("=" * 70)
P("1. 近250日 HFQ 收益压缩系数 k (仿射=分红持现 → k<1; 乘除再投资 → k=1)")
pool_date, pool = store.latest_pool()
ks = {}
for p in pool:
    c = p["code"]
    kl = kline[c]
    ds = list(kl)
    exd = {d["ex_date"]: d["dps"] for d in snaps.get(c, {}).get("dividends", []) if d.get("ex_date")}
    rr, hr = [], []
    for i in range(max(1, len(ds) - 250), len(ds)):
        if ds[i] in exd:
            continue
        a0, a1 = kl[ds[i - 1]], kl[ds[i]]
        if a0["close"] > 0 and a0["aclose"] > 0:
            rr.append(a1["close"] / a0["close"] - 1)
            hr.append(a1["aclose"] / a0["aclose"] - 1)
    big = [(r, h) for r, h in zip(rr, hr) if abs(r) > 0.005]
    ks[c] = np.median([h / r for r, h in big]) if big else float("nan")
for p in pool:
    P(f"   {p['code']} {snaps[p['code']].get('name', ''):　<6} k={ks[p['code']]:.3f}")

# ---- 2. 重建乘除红利再投资 TR 序列 ----
P("=" * 70)
P("2. 重建乘除 HFQ'(红利再投资) 并重跑全回测")
new_kline = {}
for c, kl in kline.items():
    ds = list(kl)
    n = len(ds)
    arr = np.empty((n, 8))
    exd = defaultdict(float)
    for d in snaps.get(c, {}).get("dividends", []):
        if d.get("ex_date") and (d.get("dps") or 0) > 0:
            exd[d["ex_date"]] += d["dps"]
    F = 1.0
    for i, d in enumerate(ds):
        row = kl[d]
        if i > 0 and d in exd:
            prev_close = kl[ds[i - 1]]["close"]
            if prev_close and prev_close > 0:
                F *= 1 + exd[d] / prev_close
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
    new_kline[c] = KlineView(ds, arr)

res_old = run_backtest(
    dates, kline, snaps, inp["pe"], IDLE_YIELD_PCT, idle_close=idle_close or None, start="2018-01-01"
)
res_new = run_backtest(
    dates, new_kline, snaps, inp["pe"], IDLE_YIELD_PCT, idle_close=idle_close or None, start="2018-01-01"
)
mo, mn = res_old["metrics"], res_new["metrics"]
P(
    f"   生产口径(腾讯仿射hfq): 年化{mo['annual_return_pct']}% 夏普{mo['sharpe']} 回撤{mo['max_drawdown_pct']}% "
    f"胜率{mo['win_rate_pct']}% 往返{mo['round_count']} 总收益{mo['total_return_pct']}%"
)
P(
    f"   反事实(红利再投资TR) : 年化{mn['annual_return_pct']}% 夏普{mn['sharpe']} 回撤{mn['max_drawdown_pct']}% "
    f"胜率{mn['win_rate_pct']}% 往返{mn['round_count']} 总收益{mn['total_return_pct']}%"
)
to, tn = res_old["trade_log"], res_new["trade_log"]
same = sum(
    1
    for a, b in zip(to, tn)
    if a["code"] == b["code"] and a["exec_date"] == b["exec_date"] and a["action"] == b["action"]
)
P(f"   交易序列重合: {same}/{max(len(to), len(tn))} 笔")

# ---- 3. 末日 bias 三口径对比 (池内) ----
P("=" * 70)
P("3. 末日 bias 三口径: 生产hfq / 重建TR / RAW (买入阈0.88 离场阈1.08)")
idx = len(dates) - 1
for p in pool[:10]:
    c = p["code"]
    kl, nk = kline[c], new_kline[c]
    cf_o, cf_n, cf_r = [], [], []
    la = ln = lr = None
    for d in dates:
        r = kl.get(d)
        if r and r.get("aclose"):
            la, ln, lr = r["aclose"], nk[d]["aclose"], r["close"]
        cf_o.append(la)
        cf_n.append(ln)
        cf_r.append(lr)
    bo, bn, br = bias_series(cf_o)[idx], bias_series(cf_n)[idx], bias_series(cf_r)[idx]
    fmt_bias = lambda v: "  None" if v is None else f"{v:7.3f}"
    P(f"   {c} {snaps[c].get('name', ''):　<6} hfq{fmt_bias(bo)} TR{fmt_bias(bn)} RAW{fmt_bias(br)}")
P("=" * 70)
