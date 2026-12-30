#!/usr/bin/env python3
"""全市场 ETF 份额净申赎统计（研究脚本，只读）：把一级市场行为折算成金额，观察大资金进出。

口径（重要）：
- 净申赎金额 = Δ份额(亿份) × 当日未复权价 ≈ 一级市场净流入亿元；
- 折算日先按 etf_share_scale(method='split') 还原 T-1 份额口径，拆分不算申购；
- 每只基金首个份额发布日剔除（那是新发募集，不是存量资金进出）；
- 按 etf_category 分组：broad(宽基) / industry_theme(行业主题) / style / other /
  cross_border(跨境QDII,受额度约束) / bond(债券货币,现金池噪音)。

用法（backend/ 下）：
  .venv/bin/python -I scripts/research_market_flows.py [--start 2024-01-01]
输出：控制台月度/极值表 + data/research/market_flows.png
"""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

DATA_HOME = Path(os.environ.get("PENTAD_HOME") or (Path.home() / ".etf-monitor" / "pentad"))
DB_PATH = DATA_HOME / "dailyscope.db"
OUT_PNG = DATA_HOME / "research" / "market_flows.png"

GROUP_LABEL = {
    "broad": "宽基",
    "industry_theme": "行业主题",
    "style": "风格",
    "other": "其他",
    "cross_border": "跨境",
    "bond": "债券货币",
}
GROUP_ORDER = ["broad", "industry_theme", "style", "other", "cross_border", "bond"]


def load_panel(conn: sqlite3.Connection) -> pd.DataFrame:
    """返回每只基金每个份额发布日的净申赎金额（亿元），已剔除首发日与折算跳变。"""
    shares = pd.read_sql_query(
        "SELECT code, date, shares_yi FROM etf_shares WHERE shares_yi > 0 ORDER BY code, date", conn
    )
    prices = pd.read_sql_query(
        "SELECT code, date, CASE WHEN raw_close > 0 THEN raw_close ELSE close END AS px FROM etf_daily", conn
    ).drop_duplicates(["code", "date"], keep="last")
    cats = pd.read_sql_query("SELECT code, category FROM etf_category", conn)
    splits = pd.read_sql_query("SELECT code, date, ratio FROM etf_share_scale WHERE method='split'", conn)

    price_map = {c: g.set_index("date")["px"].sort_index() for c, g in prices.groupby("code")}
    cat_map = dict(zip(cats["code"], cats["category"].fillna("unknown")))
    split_map: dict[str, list[tuple[str, float]]] = {}
    for code, day, ratio in splits.itertuples(index=False):
        split_map.setdefault(str(code), []).append((str(day)[:10], float(ratio)))

    rows = []
    for code, g in shares.groupby("code"):
        g = g.sort_values("date")
        dates = [str(d)[:10] for d in g["date"]]
        vals = g["shares_yi"].astype(float).to_numpy()
        ev = sorted(split_map.get(str(code), []))
        pmap = price_map.get(str(code))
        for i in range(1, len(dates)):
            d0, d1 = dates[i - 1], dates[i]
            # 把 d0 归一到 d1 口径：仅当折算落在 (d0, d1] 区间内才需乘回 ratio；
            # 折算在 d1 之后时两日本同口径，不动。
            base = vals[i - 1]
            for sd, ratio in ev:
                if d0 < sd <= d1:
                    base *= ratio
            delta = vals[i] - base
            if abs(delta) < 1e-9:
                continue
            px = None
            if pmap is not None and d1 in pmap.index:
                px = pmap.get(d1)
            if px is None or not np.isfinite(px) or px <= 0:
                prior = pmap[pmap.index <= d1] if pmap is not None else None
                if prior is None or prior.empty:
                    continue
                px = prior.iloc[-1]
            rows.append({"date": d1, "code": str(code), "delta_yi": delta, "amt_yi": delta * float(px)})
    df = pd.DataFrame(rows)
    df["category"] = df["code"].map(cat_map).fillna("unknown")
    return df


def plot(daily: pd.DataFrame, start: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False

    d = daily[daily["date"] >= start].copy()
    d["date"] = pd.to_datetime(d["date"])
    grp = d.groupby([d["date"], "category"])["amt_yi"].sum().unstack(fill_value=0.0)
    broad = grp.get("broad", pd.Series(0.0, index=grp.index))
    roll20 = broad.rolling(20).sum()

    monthly = grp.resample("ME").sum()
    fig, axes = plt.subplots(2, 1, figsize=(14, 10), sharex=False)
    ax = axes[0]
    ax.bar(broad.index, broad.values, width=1.0, color="#1677ff", alpha=0.35, label="宽基当日净申赎(亿)")
    ax.plot(roll20.index, roll20.values, color="#d46b08", lw=1.8, label="20日累计")
    ax.axhline(0, color="#999", lw=0.8)
    ax.set_title("全市场宽基 ETF 一级市场净申赎（份额Δ×未复权价，剔除新发与折算）")
    ax.legend(loc="upper left", fontsize=10)
    ax.grid(alpha=0.25)

    ax2 = axes[1]
    bottom = np.zeros(len(monthly))
    colors = {"broad": "#1677ff", "industry_theme": "#722ed1", "style": "#13c2c2",
              "other": "#8c8c8c", "cross_border": "#fa8c16", "bond": "#52c41a", "unknown": "#bfbfbf"}
    for cat in GROUP_ORDER + ["unknown"]:
        if cat not in monthly.columns:
            continue
        v = monthly[cat].to_numpy()
        ax2.bar(monthly.index, v, bottom=bottom, width=22,
                color=colors.get(cat, "#bfbfbf"), label=GROUP_LABEL.get(cat, cat))
        bottom += v
    ax2.axhline(0, color="#999", lw=0.8)
    ax2.set_title("月度净申赎金额按类别（亿元）")
    ax2.legend(loc="upper left", fontsize=9, ncol=6)
    ax2.grid(alpha=0.25)
    fig.tight_layout()
    OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_PNG, dpi=110)
    print(f"图已写 {OUT_PNG}")


def run(args: argparse.Namespace) -> None:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    flows = load_panel(conn)
    conn.close()

    daily = flows.groupby(["date", "category"], as_index=False)["amt_yi"].sum()
    d = daily[daily["date"] >= args.start]
    grp = d.groupby(["date", "category"])["amt_yi"].sum().unstack(fill_value=0.0)

    print(f"== 月度净申赎金额（亿元，{args.start} 起）==")
    monthly = grp.groupby(pd.to_datetime(grp.index).strftime("%Y-%m")).sum()
    cols = [c for c in GROUP_ORDER if c in grp.columns]
    print(monthly[cols].round(0).astype(int).to_string())

    if "broad" in grp.columns:
        b = grp["broad"].sort_values()
        print("\n== 宽基单日净流入 TOP10 ==")
        print(grp["broad"].sort_values(ascending=False).head(10).round(0).astype(int).to_string())
        print("\n== 宽基单日净流出 TOP5 ==")
        print(b.head(5).round(0).astype(int).to_string())
        print("\n== 近 40 个交易日宽基净申赎（亿）==")
        recent = grp["broad"].tail(40).round(0).astype(int)
        print(recent.to_string())

    plot(daily, args.start)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2024-01-01")
    run(ap.parse_args())
