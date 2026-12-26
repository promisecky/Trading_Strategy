"""ETF 原始数据后端分页：筛选、搜索、排序、分页与全局统计。"""

from __future__ import annotations

import sqlite3

import pytest

from pentad.composition import ensure_schemas
from pentad.finance.marketdata.repositories import etfs as etf_repo


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, status) VALUES (?, ?, ?, 'active')",
            [
                ("510300", "沪深300ETF", "指数型-股票"),
                ("510500", "中证500ETF", "指数型-股票"),
                ("159915", "创业板ETF", "指数型-股票"),
            ],
        )
        conn.execute("UPDATE etfs SET status='delisted' WHERE code='159915'")
        conn.executemany(
            "INSERT INTO etf_daily (date, code, close) VALUES (?, ?, 1.0)",
            [
                ("2026-01-05", "510300"),
                ("2026-01-06", "510300"),
                ("2026-01-05", "510500"),
                ("2026-01-05", "159915"),
            ],
        )
        conn.executemany(
            "INSERT INTO etf_shares (date, code, shares_yi) VALUES (?, ?, 1.0)",
            [
                ("2026-01-05", "510300"),
                ("2026-01-05", "510500"),
            ],
        )
    return conn


def test_coverage_page_filters_search_sort_and_summary() -> None:
    conn = _conn()
    page = etf_repo.list_coverage_page(conn=conn)
    assert page["total"] == 3
    assert page["page"] == 1
    assert page["page_size"] == 50
    assert [row["code"] for row in page["rows"]] == ["159915", "510300", "510500"]
    assert page["summary"] == {
        "total": 3,
        "active": 2,
        "delisted": 1,
        "with_daily": 3,
        "with_shares": 2,
        "daily_rows": 4,
        "shares_rows": 2,
    }

    delisted = etf_repo.list_coverage_page(status="delisted", conn=conn)
    assert [row["code"] for row in delisted["rows"]] == ["159915"]

    # 筛选按当前页行集的覆盖状态过滤，不改变全局 summary。
    daily = etf_repo.list_coverage_page(status="daily", conn=conn)
    assert daily["total"] == 3
    no_shares = etf_repo.list_coverage_page(status="noShares", conn=conn)
    assert [row["code"] for row in no_shares["rows"]] == ["159915"]
    assert no_shares["summary"]["total"] == 3

    searched = etf_repo.list_coverage_page(q="300", conn=conn)
    assert [row["code"] for row in searched["rows"]] == ["510300"]
    name_searched = etf_repo.list_coverage_page(q="创业板", conn=conn)
    assert [row["code"] for row in name_searched["rows"]] == ["159915"]
    assert etf_repo.list_coverage_page(q="%", conn=conn)["total"] == 0

    sorted_rows = etf_repo.list_coverage_page(
        sort_by="daily_rows", sort_order="desc", page=1, page_size=2, conn=conn
    )
    assert [row["code"] for row in sorted_rows["rows"]] == ["510300", "159915"]
    assert sorted_rows["total"] == 3
    page2 = etf_repo.list_coverage_page(
        sort_by="daily_rows", sort_order="desc", page=2, page_size=2, conn=conn
    )
    assert [row["code"] for row in page2["rows"]] == ["510500"]
    conn.close()


def test_coverage_page_validates_parameters() -> None:
    conn = _conn()
    with pytest.raises(ValueError):
        etf_repo.list_coverage_page(page=0, conn=conn)
    with pytest.raises(ValueError):
        etf_repo.list_coverage_page(page_size=201, conn=conn)
    with pytest.raises(ValueError):
        etf_repo.list_coverage_page(status="bad", conn=conn)
    with pytest.raises(ValueError):
        etf_repo.list_coverage_page(sort_by="name", conn=conn)
    conn.close()
