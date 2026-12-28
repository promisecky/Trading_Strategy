#!/usr/bin/env python3
"""国债权重倾斜（股息差 ERP）研究回测：只读本地库，不改任何策略规则。

背景：全天候防御腿固定 40/60（权益篮子/国债 511010）。用户假设：债券大牛市后
利率处于历史低位，固定 60% 国债性价比下降，应以“股息差”（A股股息率 − 10Y 国债）
做有界倾斜。本脚本做第一轮数据验证：

  信号  spread = 上证A股股息率(乐咕, 日频全历史) − 10Y国债收益率(中债, akshare)
        pct = spread 在过去 N 交易日内的因果分位（信号滞后 1 日，月度更新）
  规则  base   : w_tsy = 0.60（现状基线）
        linear : w_tsy = clip(0.70 − 0.30·pct, lo, hi)   分位高→股票便宜→降国债
        step   : pct≥q_hi→lo，pct≤q_lo→hi，否则 0.60
  成本  |Δw| × 单边 2bp（国债 ETF 免印花税，保守取往返合计）

口径：
  1) 防御段口径：allweather state='defense' 的日子，用当日 pnl 表逐票
     weight_start/day_return 还原「权益篮子日收益 r_eq」与「国债日收益 r_tsy」，
     组合日收益 = (1−w)·r_eq + w·r_tsy − cost。防御段是规则真正生效的地方。
  2) 全周期口径：把替换后的防御日收益插回 allweather 官方 day_return，
     看对整体净值/回撤/Sharpe/Calmar 的影响。
  3) pure_defense 口径：强制防御全样本，防御统计功效最高。

用法（backend/ 下运行）：
  .venv/bin/python scripts/research_treasury_tilt.py            # 用缓存信号
  .venv/bin/python scripts/research_treasury_tilt.py --fetch     # 重新拉取信号
  .venv/bin/python scripts/research_treasury_tilt.py --grid      # 参数邻域
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

TREASURY_CODE = "511010"
BASE_W = 0.60
COST_BP = 0.0002  # |Δw| 单边合计 2bp
DEFAULT_LOOKBACK = 756  # 3 年交易日
DEFAULT_BAND = (0.40, 0.70)
DATA_HOME = Path(os.environ.get("PENTAD_HOME") or (Path.home() / ".etf-monitor" / "pentad"))
CACHE_DIR = DATA_HOME / "research"
DB_PATH = DATA_HOME / "dailyscope.db"


# ---------------------------------------------------------------- 信号层
def fetch_signal() -> pd.DataFrame:
    """拉取 上证A股股息率 与 10Y国债收益率，按日对齐缓存 CSV。"""
    import akshare as ak  # 延迟导入：缓存命中时不依赖网络环境

    dv = ak.stock_a_gxl_lg(symbol="上证A股")
    dv = dv.rename(columns={"日期": "date", "股息率": "dv"})[["date", "dv"]]
    yb = ak.bond_zh_us_rate(start_date="20150101")
    yb = yb.rename(columns={"日期": "date", "中国国债收益率10年": "y10"})[["date", "y10"]]
    sig = pd.merge(dv, yb, on="date", how="inner")
    sig["date"] = sig["date"].astype(str)
    sig = sig.dropna(subset=["y10"]).sort_values("date").reset_index(drop=True)
    sig["spread"] = sig["dv"] - sig["y10"]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    sig.to_csv(CACHE_DIR / "dividend_spread.csv", index=False)
    return sig


def load_signal(fetch: bool) -> pd.DataFrame:
    cache = CACHE_DIR / "dividend_spread.csv"
    if fetch or not cache.exists():
        return fetch_signal()
    return pd.read_csv(cache, dtype={"date": str})


def causal_pct(sig: pd.DataFrame, lookback: int) -> pd.Series:
    """spread 的因果滚动分位（仅用截至当日及之前的数据，交易时再整体滞后 1 日）。"""
    s = sig["spread"].reset_index(drop=True)

    def _pct(win: np.ndarray) -> float:
        last = win[-1]
        return float((win <= last).mean())

    return s.rolling(lookback, min_periods=250).apply(_pct, raw=True)


# ---------------------------------------------------------------- 数据层
def load_sleeve(conn: sqlite3.Connection, source: str) -> pd.DataFrame:
    """还原每日防御腿结构：权益篮子归一化收益 r_eq、国债收益 r_tsy、实际组合收益 r_old。

    source='allweather'   → 仅 state='defense' 的日子
    source='pure_defense' → 该策略全部日子（强制防御）
    """
    if source == "allweather":
        rows = conn.execute(
            """SELECT p.date, p.code, p.weight_start, p.day_return, p.contribution
               FROM allweather_pnl_daily p JOIN allweather_state_daily s ON s.date=p.date
               WHERE s.state='defense' AND p.day_return IS NOT NULL"""
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT date, code, weight_start, day_return, contribution
               FROM strategy_pnl_daily
               WHERE strategy=? AND day_return IS NOT NULL""",
            (source,),
        ).fetchall()
    df = pd.DataFrame(rows, columns=["date", "code", "w", "r", "c"])
    out = []
    for d, g in df.groupby("date"):
        bond = g[g["code"] == TREASURY_CODE]
        eq = g[g["code"] != TREASURY_CODE]
        if bond.empty or eq.empty:
            continue
        r_tsy = float(bond["r"].iloc[0])
        w_eq = float(eq["w"].sum())
        if w_eq <= 0:
            continue
        r_eq = float((eq["w"] * eq["r"]).sum() / w_eq)
        out.append({"date": d, "w_eq": w_eq, "r_eq": r_eq, "r_tsy": r_tsy,
                    "r_old": float(g["c"].sum()), "n_eq": len(eq)})
    return pd.DataFrame(out).sort_values("date").reset_index(drop=True)


def load_official(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query(
        "SELECT date, state, day_return, nav FROM allweather_state_daily ORDER BY date",
        conn, parse_dates=[],
    )


# ---------------------------------------------------------------- 规则层
def weights_for(sleeve: pd.DataFrame, pct: pd.Series, sig_dates: pd.Series, rule: dict) -> pd.Series:
    """按日给出目标国债权重：信号滞后1日 + 月度更新（每月首个防御日生效前值）。"""
    pct_map = pd.Series(pct.values, index=sig_dates.values)

    def target(day: str) -> float:
        prev = sig_dates[sig_dates < day]
        if prev.empty:
            return rule.get("base", BASE_W)
        d0 = prev.iloc[-1]
        p = pct_map.get(d0, np.nan)
        if pd.isna(p):
            return rule.get("base", BASE_W)
        if rule["kind"] == "flat":
            return rule.get("base", BASE_W)
        lo, hi = rule["band"]
        if rule["kind"] == "linear":
            return float(min(max(hi - (hi - lo) * p, lo), hi))
        q_lo, q_hi = rule.get("steps", (0.20, 0.80))
        if p >= q_hi:
            return lo
        if p <= q_lo:
            return hi
        return BASE_W

    month = sleeve["date"].str[:7]
    first_of_month = month != month.shift(1)
    tg = pd.Series([target(d) for d in sleeve["date"]], index=sleeve.index)
    held = tg.where(first_of_month).ffill()
    return held.fillna(BASE_W).rename("w_tsy")


def simulate(sleeve: pd.DataFrame, w: pd.Series) -> pd.DataFrame:
    """防御日逐日重建：(1−w)·r_eq + w·r_tsy − |Δw|·cost。"""
    dw = (w - w.shift(1)).fillna(0.0).abs()
    ret = (1 - w) * sleeve["r_eq"] + w * sleeve["r_tsy"] - dw * COST_BP
    nav = (1 + ret).cumprod()
    return pd.DataFrame({"date": sleeve["date"], "w": w.values, "ret": ret.values, "nav": nav.values})


def metrics(sim: pd.DataFrame, days_per_year: float = 252.0) -> dict:
    ret = sim["ret"].values
    nav = sim["nav"].values
    n = len(ret)
    if n < 2:
        return {}
    yrs = n / days_per_year
    total = nav[-1] / nav[0] - 1.0
    cagr = (nav[-1] / nav[0]) ** (1 / yrs) - 1.0 if yrs > 0 else np.nan
    vol = ret.std(ddof=1) * np.sqrt(days_per_year)
    peak = np.maximum.accumulate(nav)
    mdd = float(((nav - peak) / peak).min())
    sharpe = float(ret.mean() / ret.std(ddof=1) * np.sqrt(days_per_year)) if ret.std(ddof=1) > 0 else np.nan
    return {"days": n, "total": total, "cagr": cagr, "vol": vol, "mdd": mdd,
            "calmar": (cagr / abs(mdd)) if mdd < 0 else np.nan, "sharpe": sharpe}


def yearly_returns(sim: pd.DataFrame) -> pd.Series:
    s = pd.Series(sim["ret"].values, index=pd.to_datetime(sim["date"]))
    return s.groupby(s.index.year).apply(lambda x: (1 + x).prod() - 1)


def splice_official(official: pd.DataFrame, sim_base: pd.DataFrame, sim_new: pd.DataFrame) -> pd.DataFrame:
    """全周期口径：非防御日用官方 day_return，防御日用重建收益替换。"""
    rep = dict(zip(sim_new["date"], sim_new["ret"]))
    base_map = dict(zip(sim_base["date"], sim_base["ret"]))
    out = official.copy()
    # 用官方口径锚定：防御日官方重建与原官方存在现金摩擦差，先算增量再叠加
    delta = {d: rep[d] - base_map[d] for d in rep if d in base_map}
    nav = 1.0
    rows = []
    for _, r in out.iterrows():
        rr = r["day_return"] if pd.notna(r["day_return"]) else 0.0
        if r["date"] in delta and r["state"] == "defense":
            rr = rr + delta[r["date"]]
        nav *= 1 + rr
        rows.append({"date": r["date"], "ret": rr, "nav": nav})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 主流程
def run(args: argparse.Namespace) -> None:
    sig = load_signal(fetch=args.fetch)
    pct = causal_pct(sig, args.lookback)
    sig = sig.assign(pct=pct.values)
    last = sig.iloc[-1]
    last_pct = last["pct"] * 100 if pd.notna(last["pct"]) else float("nan")
    print(f"== 信号快照 ==  最新 {last['date']}: 股息率 {last['dv']:.2f}%  10Y {last['y10']:.2f}%"
          f"  股息差 {last['spread']:.2f}pp  分位(近{args.lookback}日) {last_pct:.0f}%")
    annual = sig.assign(year=sig["date"].str[:4]).groupby("year")["spread"].agg(["mean", "min", "max"])
    print(annual.to_string(float_format=lambda x: f"{x:.2f}"))

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    official = load_official(conn)
    ends = {s: load_sleeve(conn, s) for s in ("allweather", "pure_defense")}
    conn.close()

    sig_dates = sig["date"]

    def build(rule: dict) -> dict:
        res = {}
        for src, sl in ends.items():
            w = weights_for(sl, sig["pct"], sig_dates, rule)
            res[src] = simulate(sl, w)
        return res

    rules = {
        "base 0.60": {"kind": "flat", "base": BASE_W, "lookback": args.lookback, "band": DEFAULT_BAND},
        "linear 0.40-0.70": {"kind": "linear", "lookback": args.lookback, "band": DEFAULT_BAND},
        "step 20/80": {"kind": "step", "lookback": args.lookback, "band": DEFAULT_BAND, "steps": (0.20, 0.80)},
    }

    print("\n== 防御段口径（仅防御日链式净值，CAGR 按防御日年化）==")
    hdr = (f"{'规则':<16}{'样本':<12}{'天数':>5}{'累计':>8}{'年化':>8}"
           f"{'波动':>7}{'最大回撤':>9}{'Calmar':>8}{'Sharpe':>8}")
    sims = {}
    for name, rule in rules.items():
        sims[name] = build(rule)
    for src in ("allweather", "pure_defense"):
        print(f"-- {src}")
        print(hdr)
        for name in rules:
            m = metrics(sims[name][src])
            print(f"{name:<16}{src:<12}{m['days']:>5}{m['total']*100:>7.1f}%{m['cagr']*100:>7.1f}%"
                  f"{m['vol']*100:>6.1f}%{m['mdd']*100:>8.1f}%{m['calmar']:>8.2f}{m['sharpe']:>8.2f}")

    print("\n== 全周期口径（防御日收益替换后重链净值）==")
    for name in ("linear 0.40-0.70", "step 20/80"):
        sim_new = splice_official(official, sims["base 0.60"]["allweather"], sims[name]["allweather"])
        mb = metrics(sim_new)
        base_spliced = splice_official(official, sims["base 0.60"]["allweather"], sims["base 0.60"]["allweather"])
        m0 = metrics(base_spliced)
        print(f"{name:<16} CAGR {mb['cagr']*100:.2f}% (基线 {m0['cagr']*100:.2f}%)  "
              f"maxDD {mb['mdd']*100:.1f}% (基线 {m0['mdd']*100:.1f}%)  "
              f"Calmar {mb['calmar']:.2f} (基线 {m0['calmar']:.2f})  "
              f"Sharpe {mb['sharpe']:.2f} (基线 {m0['sharpe']:.2f})")

    print("\n== 防御腿年度收益对比（pure_defense 全样本）==")
    tab = pd.DataFrame({name: yearly_returns(sims[name]["pure_defense"]) for name in rules})
    print((tab * 100).round(2).to_string())

    if args.grid:
        print("\n== 参数邻域（防御段 Calmar / 年化，allweather 防御日）==")
        print(f"{'lookback':>8} {'band':>12} {'kind':>7} {'累计':>8} {'年化':>7} {'maxDD':>7} {'Calmar':>7}")
        for lb in (250, 504, 756):
            p2 = causal_pct(sig, lb)
            sig2 = sig.assign(pct=p2.values)
            for band in ((0.50, 0.70), (0.40, 0.70), (0.30, 0.70)):
                for kind in ("linear", "step"):
                    rule = {"kind": kind, "lookback": lb, "band": band, "steps": (0.20, 0.80)}
                    w = weights_for(ends["allweather"], sig2["pct"], sig_dates, rule)
                    m = metrics(simulate(ends["allweather"], w))
                    print(f"{lb:>8} {str(band):>12} {kind:>7} {m['total']*100:>7.1f}% {m['cagr']*100:>6.1f}%"
                          f" {m['mdd']*100:>6.1f}% {m['calmar']:>7.2f}")

    sim_out = CACHE_DIR / "tilt_baseline_vs_linear.csv"
    out = pd.concat([
        sims["base 0.60"]["allweather"].add_prefix("base_"),
        sims["linear 0.40-0.70"]["allweather"].add_prefix("lin_")[["lin_date", "lin_w", "lin_nav"]],
    ], axis=1)
    out.to_csv(sim_out, index=False)
    print(f"\n明细已写 {sim_out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true", help="重新拉取信号源")
    ap.add_argument("--lookback", type=int, default=DEFAULT_LOOKBACK)
    ap.add_argument("--grid", action="store_true", help="参数邻域扫描")
    run(ap.parse_args())
    sys.exit(0)
