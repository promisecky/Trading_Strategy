"""对抗性审计: 价值回归回测收益/数据准确性/新鲜度 (只读, 不写库)。"""

from __future__ import annotations

import json
import os
import pickle
import sqlite3
import sys
import time
import urllib.request

os.environ["VALUE_NO_PREWARM"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from base.config import DB_PATH
from base.store.calendar_repo import get_trade_days
from value import store
from value.backtest import run_backtest
from value.config import (
    COST_COMMISSION_BP,
    IDLE_FUND_CODE,
    IDLE_YIELD_PCT,
    SCHEMA_VERSION,
    STAMP_TAX_BP_LEGACY,
    STAMP_TAX_BP_NEW,
    STAMP_TAX_CUT_DATE,
    TRADING_DAYS_PER_YEAR,
)

T0 = time.time()
conn = sqlite3.connect(str(DB_PATH))
conn.row_factory = sqlite3.Row
P = print

# ================= 1. 新鲜度 =================
P("=" * 70)
P("1. 新鲜度审计")
latest = store.latest_kline_dates()
gmax = max(latest.values())
days = get_trade_days(end="2026-11-21")
target = days[-1]
P(f"日历最近交易日(≤今天) = {target} | 库内全宇宙最大K线日 = {gmax} | 样本数={len(latest)}")
lag = {c: d for c, d in latest.items() if d < gmax}
P(f"落后于 {gmax} 的个股: {len(lag)} 只")
for c, d in sorted(lag.items(), key=lambda x: x[1]):
    P(f"   {c} 最后K线日={d}")
missing_adj = store.codes_missing_adj()
P(f"未双价迁移(被排除出回测宇宙): {len(missing_adj)} 只 {missing_adj[:10]}")
pe_max = {r["code"]: r["d"] for r in conn.execute("SELECT code, MAX(date) d FROM value_pe GROUP BY code")}
pe_lag = {c: d for c, d in pe_max.items() if d < gmax}
P(f"PE 落后于 {gmax} 的个股: {len(pe_lag)} 只 {sorted(pe_lag.items())[:10]}")
P(f"闲钱基金 {IDLE_FUND_CODE} 最后K线日 = {latest.get(IDLE_FUND_CODE)}")
pool_date, pool = store.latest_pool()
P(f"最新池重建日 = {pool_date} 池内 {len(pool)} 只")
lag_set = set(lag)
P(f"落后个股 ∩ 当前池 = {sorted(lag_set & {p['code'] for p in pool})}")
with open(DB_PATH.parent / "value_state.json", encoding="utf-8") as input_file:
    st_json = json.load(input_file)
fp_now = f"s{SCHEMA_VERSION}|{gmax}|{len(latest)}|{pool_date or ''}|m{len(missing_adj)}"
P(
    f"value_state.json 指纹匹配={st_json.get('fp') == fp_now} rules={st_json.get('rules')} "
    f"state.last_date={st_json.get('state', {}).get('last_date')}"
)

# ================= 2. 数据质量 =================
P("=" * 70)
P("2. 数据质量审计 (SQL)")
q = conn.execute(
    "SELECT COUNT(*) n FROM value_kline WHERE NOT (open>0 AND close>0 AND high>0 AND low>0 "
    "AND aopen>0 AND aclose>0 AND ahigh>0 AND alow>0 AND high>=low AND ahigh>=alow)"
).fetchone()["n"]
P(f"非正价/高低倒挂脏行: {q}")
q = conn.execute(
    "SELECT COUNT(*) n FROM (SELECT code,date,COUNT(*) c FROM value_kline GROUP BY 1,2 HAVING c>1)"
).fetchone()["n"]
P(f"重复(code,date): {q}")
q = conn.execute("SELECT COUNT(*) n FROM value_kline WHERE aopen IS NULL OR aclose IS NULL").fetchone()["n"]
P(f"缺HFQ行数: {q}")
# 日历缺口: 以全宇宙日期并集为日历, 检查当前池个股近一年缺口
cal = {r["date"] for r in conn.execute("SELECT DISTINCT date FROM value_kline WHERE date>=?", ("2025-01-01",))}
gap_report = []
for p in pool:
    have = {
        r["date"]
        for r in conn.execute("SELECT date FROM value_kline WHERE code=? AND date>=?", (p["code"], "2025-01-01"))
    }
    miss = sorted(cal - have)
    if miss:
        gap_report.append((p["code"], len(miss), miss[:3], miss[-3:]))
P(f"当前池个股 2025 以来相对日历并集缺口: {len(gap_report)} 只")
for c, n, a, b in gap_report:
    P(f"   {c} 缺{n}天 首{a} 末{b}")

# ================= 3. 双价一致性(分红跳变对齐) =================
P("=" * 70)
P("3. RAW/HFQ 复权比跳变 vs 除权日 (抽样)")
for code in ("600036", "000895", "601088"):
    kl = store.get_kline(code)
    ds = sorted(kl)
    divs = {d["ex_date"]: d["dps"] for d in (store.get_snapshot(code) or {}).get("dividends", []) if d.get("ex_date")}
    jumps, bad = 0, []
    for i in range(1, len(ds)):
        r0 = kl[ds[i - 1]]["aclose"] / kl[ds[i - 1]]["close"]
        r1 = kl[ds[i]]["aclose"] / kl[ds[i]]["close"]
        if abs(r1 / r0 - 1) > 1e-6:
            jumps += 1
            dps = divs.get(ds[i])
            exp = 1 + (dps or 0) / kl[ds[i - 1]]["close"]
            if dps is None or abs(r1 / r0 - exp) > 0.02:
                bad.append((ds[i], round(r1 / r0, 4), round(exp, 4), dps))
    P(f"   {code}: 跳变{jumps}次, 与除权日/dps 不符 {len(bad)} 处 {bad[:3]}")

# ================= 4. 外部行情交叉验证 =================
P("=" * 70)
P("4. 外部交叉验证 (腾讯实时行情 vs 库内末日收盘)")
try:
    codes = ["600036", "000895", "601088"]
    sym = ",".join(("sh" if c.startswith(("6", "9", "5")) else "sz") + c for c in codes)
    with urllib.request.urlopen(f"https://qt.gtimg.cn/q={sym}", timeout=15) as r:
        txt = r.read().decode("gbk", "ignore")
    for line in txt.strip().split(";"):
        if "=" not in line:
            continue
        f = line.split("=")[1].strip('"').split("~")
        if len(f) > 4:
            code, ext_px = f[2], float(f[3])
            row = store.last_price_row(code)
            if not row or not ext_px:
                P(f"   {code} 缺少可比较价格")
                continue
            ok = abs(ext_px - row[1]) / ext_px < 0.002
            P(f"   {code} 外部现价={ext_px} 库内{row[0]}收盘={row[1]} 一致={ok}")
except Exception as e:
    P(f"   外部行情获取失败: {type(e).__name__} {e}")

# ================= 5. 回测账务重演 =================
P("=" * 70)
P("5. 回测账务对抗性重演 (start=2018-01-01)")
inp = None
try:
    with open(DB_PATH.parent / "value_inputs.pkl", "rb") as f:
        d = pickle.load(f)
    if d.get("fp") == fp_now and d.get("fmt") == 3:
        inp = d["data"]
        P("   输入集: value_inputs.pkl (指纹与库一致=生产同数据集)")
except Exception as e:
    P(f"   pkl 加载失败: {e}")
if inp is None:
    t = time.time()
    counts = store.kline_row_counts()
    codes = sorted(c for c in counts if counts[c] > 0 and c not in set(missing_adj))
    kline = {c: store.get_kline(c) for c in codes}
    dates = sorted({dd for kl in kline.values() for dd in kl})
    snaps, pe = {}, {}
    for c in codes:
        s = store.get_snapshot(c)
        if s:
            snaps[c] = s
        pe[c] = store.get_pe(c)
    inp = {"codes": codes, "kline": kline, "dates": dates, "snapshots": snaps, "pe": pe}
    P(f"   输入集: 现读DB ({time.time() - t:.0f}s)")

dates = inp["dates"]
kline = inp["kline"]
fund = kline.get(IDLE_FUND_CODE, {})
raw_idle_close = {dd: (row.get("aclose") if isinstance(row, dict) else row["aclose"]) for dd, row in fund.items()}
idle_close = {dd: v for dd, v in raw_idle_close.items() if v}
res = run_backtest(
    dates, kline, inp["snapshots"], inp["pe"], IDLE_YIELD_PCT, idle_close=idle_close or None, start="2018-01-01"
)
hist, trades, metrics = res["history"], res["trade_log"], res["metrics"]
P(f"   区间 {hist[0]['date']} ~ {hist[-1]['date']}  metrics={metrics}")

errs = []
# 5a 执行日=信号日次日(卖可顺延), 成交价=执行日开盘
didx = {dd: i for i, dd in enumerate(dates)}
buy_by_code = {}
for t in trades:
    i_s, i_e = didx[t["date"]], didx[t["exec_date"]]
    if i_e < i_s + 1:
        errs.append(f"执行早于次日: {t}")
    row = kline[t["code"]].get(t["exec_date"])
    if row is None or abs(row["open"] - t["price"]) > 1e-9:
        errs.append(f"成交价≠执行日开盘: {t['code']} {t['exec_date']}")
    if t["action"] == "BUY":
        buy_by_code[t["code"]] = t
        if abs(t["shares"] * t["price"] - (t["amount"] - t["amount"] * COST_COMMISSION_BP / 1e4)) > 1e-6:
            errs.append(f"买入股数×价≠净额: {t}")
    else:
        b = buy_by_code.pop(t["code"], None)
        if b:
            br = COST_COMMISSION_BP / 1e4
            sr = (
                COST_COMMISSION_BP + (STAMP_TAX_BP_NEW if t["exec_date"] >= STAMP_TAX_CUT_DATE else STAMP_TAX_BP_LEGACY)
            ) / 1e4
            aopen_b = kline[b["code"]][b["exec_date"]]["aopen"]
            aopen_s = row["aopen"]
            net = b["amount"] * (1 - br) * (aopen_s / aopen_b) * (1 - sr)
            if abs(net - t["net_proceeds"]) / max(net, 1e-9) > 1e-6:
                errs.append(f"SELL净额不复现: {t['code']} {t['exec_date']} 期望{net:.6f} 实际{t['net_proceeds']}")
            if abs(round((net / b["amount"] - 1) * 100, 2) - t["pnl_pct"]) > 0.011:
                errs.append(f"pnl_pct不复现: {t}")
P(f"   5a 交易执行/成本/实现盈亏复现: {'OK' if not errs else f'{len(errs)}处异常'}")
for err in errs[:5]:
    P("      ", err)

# 5b 现金+权益恒等式逐日重演
errs2 = []
daily_factor = (1 + IDLE_YIELD_PCT / 100) ** (1 / TRADING_DAYS_PER_YEAR)
cf: dict[str, dict[str, float | None]] = {c: {} for c in kline}
for c, kl in kline.items():
    last = None
    for dd in dates:
        row = kl.get(dd)
        if row is not None and row.get("aclose"):
            last = row["aclose"]
        cf[c][dd] = last
cash = 1.0
pos = {}
by_exec: dict[str, list[dict]] = {}
for t in trades:
    by_exec.setdefault(t["exec_date"], []).append(t)
si = didx[hist[0]["date"]]
for i, dd in enumerate(dates[si:], start=0):
    for execution in by_exec.get(dd, []):
        if execution["action"] == "BUY":
            cash -= execution["amount"]
            pos[execution["code"]] = (
                execution["amount"] * (1 - COST_COMMISSION_BP / 1e4) / kline[execution["code"]][dd]["aopen"]
            )
        else:
            cash += execution["net_proceeds"]
            pos.pop(execution["code"], None)
    grew = False
    cur, prev = idle_close.get(dd), (idle_close.get(dates[didx[dd] - 1]) if didx[dd] > 0 else None)
    if cur and prev:
        cash *= cur / prev
        grew = True
    if not grew:
        cash *= daily_factor
    h = hist[i]
    if abs(cash - h["cash"]) > 1e-5:
        errs2.append(f"现金恒等式破 {dd}: 重演{cash:.6f} vs 回测{h['cash']}")
    eq = cash + sum(sh * (cf[c][dd] or 0) for c, sh in pos.items())
    if abs(eq - h["equity"]) > 1e-4:
        errs2.append(f"权益恒等式破 {dd}: 重演{eq:.6f} vs 回测{h['equity']}")
P(f"   5b 逐日现金/权益恒等式({len(hist)}天): {'OK' if not errs2 else f'{len(errs2)}处异常'}")
for err in errs2[:5]:
    P("      ", err)

# 5c 池纪律: 买入必须属于信号日生效池
rebuilds = res["pool_rebuilds"]
pool_at = []
for rb in rebuilds:
    pool_at.append((rb["date"], set(rb["codes"])))
errs3 = []
for t in trades:
    if t["action"] != "BUY":
        continue
    eff = [s for d, s in pool_at if d <= t["date"]]
    if not eff or t["code"] not in eff[-1]:
        errs3.append(f"买入不在生效池: {t['code']} {t['date']}")
qdays = [
    dd for dd in dates if int(dd[5:7]) in (1, 4, 7, 10) and (dd == dates[0] or dates[didx[dd] - 1][5:7] != dd[5:7])
]
if [rb["date"] for rb in rebuilds] != [dd for dd in qdays if dd >= hist[0]["date"]]:
    errs3.append("池重建日 ≠ 季度首交易日序列")
P(f"   5c 池纪律/季度重建({len(rebuilds)}次): {'OK' if not errs3 else errs3[:3]}")

# 5d 指标独立复算
eq = [h["equity"] for h in hist]
rets = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq))]
ny = len(eq) / TRADING_DAYS_PER_YEAR
ann = (eq[-1] / eq[0]) ** (1 / ny) - 1
rf_d = 2.0 / 100 / TRADING_DAYS_PER_YEAR
ex = [r - rf_d for r in rets]
m = sum(ex) / len(ex)
v = sum((x - m) ** 2 for x in ex) / len(ex)
sharpe = m / v**0.5 * TRADING_DAYS_PER_YEAR**0.5
peak, mdd = eq[0], 0.0
for x in eq:
    peak = max(peak, x)
    mdd = min(mdd, x / peak - 1)
sells = [t for t in trades if t["action"] == "SELL"]
wr = sum(1 for t in sells if (t.get("pnl_pct") or 0) > 0) / len(sells) * 100
P(
    f"   5d 独立复算: 年化{ann * 100:.2f}% 夏普{sharpe:.2f} 最大回撤{mdd * 100:.2f}% 胜率{wr:.1f}% "
    f"| 回测器: 年化{metrics['annual_return_pct']}% 夏普{metrics['sharpe']} 回撤{metrics['max_drawdown_pct']}% 胜率{metrics['win_rate_pct']}%"
)

from _tmp_audit_live import compare_live

compare_live(metrics, res, lag_set, inp)

P("=" * 70)
P(f"审计完成, 耗时 {time.time() - T0:.0f}s")
