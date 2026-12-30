"""统一 A 股权益标的池：以 etf_category 分类为准，未分类旧数据才回退名称正则。"""

from __future__ import annotations

import sqlite3

from pentad.composition import ensure_schemas
from pentad.finance.classification.universe import is_equity_etf, load_etf_meta


def test_equity_pool_uses_classification_instead_of_name_regex() -> None:
    # 名称含“黄金/标普”但分类为 A 股行业/风格：旧正则误杀，分类口径纳入。
    assert is_equity_etf("指数型-股票", "industry_theme", "黄金股ETF工银") is True
    assert is_equity_etf("指数型-股票", "style", "标普A股红利ETF华宝") is True
    # 分类为跨境/债券的指数型-股票必须排除。
    assert is_equity_etf("指数型-股票", "cross_border", "港股通ETF") is False
    assert is_equity_etf("指数型-股票", "bond", "科创债ETF") is False
    # other 中股票型综合主题纳入；货币/商品型按 fund_type 排除。
    assert is_equity_etf("指数型-股票", "other", "央企ETF") is True
    assert is_equity_etf("货币型-普通货币", "other", "货币ETF") is False
    assert is_equity_etf("指数型-其他", "other", "黄金ETF") is False
    # 未分类旧数据保留名称兜底，避免最小化库/过渡期直接掉池。
    assert is_equity_etf("指数型-股票", None, "黄金ETF") is False
    assert is_equity_etf("指数型-股票", None, "沪深300ETF") is True


def test_load_etf_meta_joins_category_and_tolerates_missing_table() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, status) VALUES (?, ?, ?, 'active')",
            [
                ("159315", "黄金股ETF工银", "指数型-股票"),
                ("513130", "恒生科技ETF", "指数型-股票"),
            ],
        )
        conn.execute(
            "INSERT INTO etf_category (code, category, industry, board) VALUES (?, ?, ?, NULL)",
            ("159315", "industry_theme", "resources"),
        )
        conn.execute(
            "INSERT INTO etf_category (code, category, industry, board) VALUES (?, ?, NULL, NULL)",
            ("513130", "cross_border"),
        )
    rows = {row["code"]: row for row in load_etf_meta(conn)}
    assert rows["159315"]["category"] == "industry_theme"
    assert rows["513130"]["category"] == "cross_border"

    bare = sqlite3.connect(":memory:")
    bare.row_factory = sqlite3.Row
    bare.execute("CREATE TABLE etfs (code TEXT, name TEXT, fund_type TEXT)")
    bare.execute("INSERT INTO etfs VALUES ('510300', '沪深300ETF', '指数型-股票')")
    loaded = load_etf_meta(bare)
    assert loaded == [
        {"code": "510300", "name": "沪深300ETF", "fund_type": "指数型-股票", "category": None}
    ]
