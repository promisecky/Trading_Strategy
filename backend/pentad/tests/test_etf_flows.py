"""份额流量物化表口径测试：只存宽基、折算还原、新发剔除、增量幂等、区间统计。"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from pentad.finance.marketdata import flows


def _days(count: int) -> list[str]:
    days: list[str] = []
    cur = date(2026, 1, 5)
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur.isoformat())
        cur += timedelta(days=1)
    return days


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.executescript(
        """
        CREATE TABLE etfs (code TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE etf_category (code TEXT PRIMARY KEY, category TEXT);
        CREATE TABLE etf_daily (date TEXT, code TEXT, close REAL, raw_close REAL, PRIMARY KEY (date, code));
        CREATE TABLE etf_shares (date TEXT, code, shares_yi REAL, PRIMARY KEY (date, code));
        CREATE TABLE etf_share_scale (date TEXT, code TEXT, ratio REAL, method TEXT);
        CREATE TABLE etf_flow_daily (
            date TEXT NOT NULL, code TEXT NOT NULL, name TEXT, category TEXT,
            delta_shares_yi REAL NOT NULL, price REAL, amt_yi REAL NOT NULL,
            split_adj INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (date, code));
        """
    )
    days = _days(50)
    # 510001 宽基恒定→无行；510002 宽基第40日 ×5 折算（口径跳变，非申购）；
    # 510003 宽基第45日 10→12 真实申购；510004 行业主题第45日真实申购（应被剔除）。
    spec = {
        "510001": ("broad", 0, 1.0),
        "510002": ("broad", 40, 5.0),
        "510003": ("broad", 45, 1.2),
        "510004": ("industry_theme", 45, 1.2),
    }
    for code, (category, jump_day, jump_to) in spec.items():
        c.execute("INSERT INTO etfs VALUES (?, ?)", (code, f"测试{code}"))
        c.execute("INSERT INTO etf_category VALUES (?, ?)", (code, category))
        for i, d in enumerate(days):
            shares = jump_to * 10.0 if (jump_day and i >= jump_day) else 10.0
            c.execute("INSERT INTO etf_shares VALUES (?, ?, ?)", (d, code, shares))
            c.execute("INSERT INTO etf_daily VALUES (?, ?, 2.0, 2.0)", (d, code))
    c.execute("INSERT INTO etf_share_scale VALUES (?, '510002', 5.0, 'split')", (days[40],))
    c.commit()
    return c


def test_refresh_only_broad_and_split_flow_semantics() -> None:
    c = _conn()
    result = flows.refresh(c, full=True)
    assert result["mode"] == "full" and result["rows"] > 0

    rows = {
        (d, code): (delta, amt, adj)
        for d, code, _n, cat, delta, _p, amt, adj in c.execute(
            "SELECT date, code, name, category, delta_shares_yi, price, amt_yi, split_adj FROM etf_flow_daily"
        )
    }
    days = _days(50)
    # 只存宽基：行业主题 510004 即使有真实申购也不入库
    assert not [k for k in rows if k[1] == "510004"]
    assert all(cat == "broad" for (_d, _c, cat) in
               c.execute("SELECT date, code, category FROM etf_flow_daily"))
    # 折算日：50 − 10×5 = 0，不产生行
    assert (days[40], "510002") not in rows
    # 宽基真实申购：+2 亿份 × 2 元 = 4 亿
    delta, amt, _adj = rows[(days[45], "510003")]
    assert abs(delta - 2.0) < 1e-6 and abs(amt - 4.0) < 1e-6
    # 恒定份额无任何行
    assert not [key for key in rows if key[1] == "510001"]


def test_refresh_incremental_is_idempotent() -> None:
    c = _conn()
    flows.refresh(c, full=True)
    before = c.execute("SELECT COUNT(*), COALESCE(SUM(amt_yi), 0) FROM etf_flow_daily").fetchone()
    second = flows.refresh(c)
    after = c.execute("SELECT COUNT(*), COALESCE(SUM(amt_yi), 0) FROM etf_flow_daily").fetchone()
    assert second["mode"] == "incremental"
    assert before == after


def test_read_models() -> None:
    c = _conn()
    flows.refresh(c, full=True)
    days = _days(50)
    series = flows.daily_series(c, days[0], days[-1])
    hit = [row for row in series if row["date"] == days[45] and abs(row["amt_yi"] - 4.0) < 1e-6]
    assert hit
    assert "category" not in hit[0]  # 只读模型已去掉类别维度
    detail = flows.day_detail(c, days[45])
    assert [r["code"] for r in detail["top_in"]] == ["510003"]
    assert "category" not in detail["top_in"][0]
    stats = flows.range_stats(c, days[0], days[-1])
    assert stats["top_in"][0]["code"] == "510003"
    assert stats["total_amt_yi"] == 4.0
    assert stats["trading_days"] == 1
    meta = flows.meta(c)
    assert meta["first_date"] == days[45] and meta["latest_date"] == days[45]


def test_cost_and_chips() -> None:
    """510002 第40日 ×5 折算（非申购，成本不动）；510003 第45日 +2亿份@2元。"""
    c = _conn()
    flows.refresh(c, full=True)
    days = _days(50)
    res = flows.cost_and_chips(c, "510003", days[0], days[-1])
    assert res["latest_cost"] == 2.0  # 唯一一次申购价 = 均价
    assert res["latest_price"] == 2.0
    # 筹码堆在 2.0 附近，且总量 = 净申购 2 亿份
    assert res["chips"] and abs(sum(b["shares"] for b in res["chips"]) - 2.0) < 1e-6
    # 折算日不产生成本序列跳变（510002 只有折算、无真实申赎 → 无流量行 → 序列空）
    empty = flows.cost_and_chips(c, "510002", days[0], days[-1])
    assert empty["series"] == []


def test_index_bucket_grouping() -> None:
    """名字归堆：两只沪深300基金合并成一个指数堆；金额相加。"""
    c = _conn()
    days = _days(50)
    # 追加两只沪深300基金，各第45日申购，验证合并到同一 '沪深300' 堆
    for code, add in (("510006", 3.0), ("510007", 2.0)):
        c.execute("INSERT INTO etfs VALUES (?, ?)", (code, f"沪深300ETF{code[-1]}"))
        c.execute("INSERT INTO etf_category VALUES (?, 'broad')", (code,))
        for i, d in enumerate(days):
            shares = 10.0 + (add if i >= 45 else 0.0)
            c.execute("INSERT INTO etf_shares VALUES (?, ?, ?)", (d, code, shares))
            c.execute("INSERT INTO etf_daily VALUES (?, ?, 2.0, 2.0)", (d, code))
    c.commit()
    flows.refresh(c, full=True)

    labels = {b["label"]: b for b in flows.index_buckets(c, days[0], days[-1])}
    assert "沪深300" in labels
    assert labels["沪深300"]["funds"] == 2
    # (3+2) 亿份 × 2 元 = 10 亿，合并进一个指数堆
    assert labels["沪深300"]["net_amt_yi"] == 10.0


def test_cost_and_chips_by_index_and_overview() -> None:
    c = _conn()
    days = _days(50)
    # 让 510001/510002 名字带沪深300，510003 带科创50，构造同指数多基金合并
    c.execute("UPDATE etfs SET name='沪深300ETF甲' WHERE code='510001'")
    c.execute("UPDATE etfs SET name='沪深300ETF乙' WHERE code='510002'")
    c.execute("UPDATE etfs SET name='科创50ETF丙' WHERE code='510003'")
    c.commit()
    flows.refresh(c, full=True)

    res = flows.cost_and_chips_by_index(c, "科创50", days[0], days[-1])
    # 科创50 堆只有 510003 一次 +2亿份@2元；无指数日线 → 参考基准退化为其价格(2.0)
    assert res["funds"] == 1
    assert res["latest_level"] == 2.0 and res["latest_cost"] == 2.0  # 成本=点位=2.0
    assert res["total_money_yi"] == 4.0

    ov = flows.flow_overview(c, days[0], days[-1])
    assert ov["total_cum_yi"] == 4.0  # 只有 510003 真实流量
    assert any(b["label"] == "科创50" for b in ov["buckets"])
