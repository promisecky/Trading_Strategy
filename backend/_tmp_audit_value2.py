"""对抗性审计 round2: 复权跳变精查(容舍入+配股)/落后个股影响量化/成本容差复核。"""

import os
import pickle
import sys

os.environ["VALUE_NO_PREWARM"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from base.config import DB_PATH
from value import store
from value.backtest import run_backtest
from value.config import IDLE_FUND_CODE, IDLE_YIELD_PCT

P = print
LAG = [
    "001248",
    "301666",
    "301707",
    "301717",
    "603459",
    "688180",
    "688220",
    "688235",
    "688266",
    "688322",
    "688331",
    "688428",
    "688469",
    "688796",
    "688797",
    "688820",
    "688825",
    "688826",
    "688836",
    "688981",
    "601059",
    "601198",
]

# ---- 1. 复权比跳变精查: 舍入容差 + 除权日大跳变核对 ----
P("=" * 70)
P("1. 复权比跳变精查 (舍入容差=0.011/price, 除权日按 1+dps/prev_close)")
for code in ("600036", "000895", "601088", "688981"):
    kl = store.get_kline(code)
    ds = sorted(kl)
    divs = {d["ex_date"]: d["dps"] for d in (store.get_snapshot(code) or {}).get("dividends", []) if d.get("ex_date")}
    big_nonex, ex_miss, ex_ok = [], 0, 0
    for i in range(1, len(ds)):
        c0, c1 = kl[ds[i - 1]]["close"], kl[ds[i]]["close"]
        r = (kl[ds[i]]["aclose"] / c1) / (kl[ds[i - 1]]["aclose"] / c0)
        tol = 0.011 / min(c0, c1) + 1e-4  # HFQ 价分位舍入噪声带
        dps = divs.get(ds[i])
        if dps:
            exp = 1 + dps / c0
            if abs(r - exp) <= tol + 0.01 * exp:
                ex_ok += 1
            else:
                ex_miss += 1
                if ex_miss <= 3:
                    big_nonex.append((ds[i], round(r, 4), round(exp, 4), "除权日不符"))
        elif abs(r - 1) > max(tol, 0.004):  # 非除权日 >0.4% 跳变 = 配股/送转/可疑断层
            big_nonex.append((ds[i], round(r, 4), None, "非除权大跳变"))
    P(
        f"   {code}: 除权日吻合{ex_ok} 除权日不符{ex_miss} 非除权大跳变{len([b for b in big_nonex if b[3] == '非除权大跳变'])}"
    )
    for b in big_nonex[:6]:
        P("      ", b)

# ---- 2. 落后个股影响量化 ----
P("=" * 70)
P("2. 落后个股(停更于2026-09-08/09-14)对回测的影响量化")
with open(DB_PATH.parent / "value_inputs.pkl", "rb") as f:
    d = pickle.load(f)
inp = d["data"]
dates = inp["dates"]
res = run_backtest(
    dates,
    inp["kline"],
    inp["snapshots"],
    inp["pe"],
    IDLE_YIELD_PCT,
    idle_close={dd: r["aclose"] for dd, r in inp["kline"].get(IDLE_FUND_CODE, {}).items() if r.get("aclose")} or None,
    start="2018-01-01",
)
lagset = set(LAG)
for rb in res["pool_rebuilds"]:
    if rb["date"] >= "2026-06-01":
        hit = sorted(lagset & set(rb["codes"]))
        P(f"   池重建 {rb['date']}: {len(rb['codes'])}只, 含停更股 {hit}")
late = [t for t in res["trade_log"] if t["code"] in lagset and t["date"] >= "2026-08-01"]
P(f"   2026-08 以来涉及停更股的信号/成交: {[(t['date'], t['exec_date'], t['code'], t['action']) for t in late]}")
held = [t for t in res["trade_log"] if t["code"] in lagset and t["action"] == "BUY" and t["exec_date"] >= "2026-06-01"]
P(f"   2026-06 以来停更股买入: {[(t['exec_date'], t['code']) for t in held]}")

# ---- 3. 成本容差复核(放宽到 6 位舍入带) ----
P("=" * 70)
P("3. SELL 净额复核 (容差=绝对 5e-6, 即 round(net,6) 舍入带)")
from value.config import COST_COMMISSION_BP, STAMP_TAX_BP_LEGACY, STAMP_TAX_BP_NEW, STAMP_TAX_CUT_DATE

buy = {}
bad = 0
for t in res["trade_log"]:
    if t["action"] == "BUY":
        buy[t["code"]] = t
        continue
    b = buy.pop(t["code"], None)
    if not b:
        continue
    br = COST_COMMISSION_BP / 1e4
    sr = (
        COST_COMMISSION_BP + (STAMP_TAX_BP_NEW if t["exec_date"] >= STAMP_TAX_CUT_DATE else STAMP_TAX_BP_LEGACY)
    ) / 1e4
    net = (
        b["amount"]
        * (1 - br)
        * (inp["kline"][t["code"]][t["exec_date"]]["aopen"] / inp["kline"][b["code"]][b["exec_date"]]["aopen"])
        * (1 - sr)
    )
    if abs(net - t["net_proceeds"]) > 5e-6:
        bad += 1
        P(f"      真异常: {t['code']} {t['exec_date']} 期望{net:.8f} 实际{t['net_proceeds']}")
P(f"   超出舍入带的净额异常: {bad} / {sum(1 for t in res['trade_log'] if t['action'] == 'SELL')} 笔卖出")
