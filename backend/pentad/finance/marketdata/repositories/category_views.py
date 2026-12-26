"""ETF 静态分类清单：代码库 CSV 快照的读取、落库迁移与只读读模型。

分类不再由名称/类型规则生成，也没有“待标记/已确认”状态。唯一事实源是
`marketdata/etf_categories_static.csv`；`ensure_category_schema` 负责把旧库的
规则表与确认列迁移为静态四列表，`sync_static_categories` 把静态清单同步到
`etf_category`，页面与策略只读这张表。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.marketdata.categories import (
    CATEGORIES,
    INDUSTRY_THEME,
)
from pentad.finance.marketdata.repositories import metadata as metadata_repo


def summary(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """返回全量 ETF 与静态分类的统计汇总（不含确认/待标记状态）。"""
    conn = conn or get_conn()
    total_row = conn.execute(
        "SELECT COUNT(*), SUM(CASE WHEN status='active' THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN status='delisted' THEN 1 ELSE 0 END) FROM etfs"
    ).fetchone()
    total = int(total_row[0] or 0)
    active = int(total_row[1] or 0)
    delisted = int(total_row[2] or 0)
    classified, active_classified = _classified(conn)
    category_counts = {item.value: 0 for item in metadata_repo.list_categories(conn)}
    for category, count in conn.execute(
        "SELECT c.category, COUNT(*) FROM etfs e JOIN etf_category c ON c.code=e.code GROUP BY c.category"
    ):
        if str(category) in category_counts:
            category_counts[str(category)] = int(count)
    industry_counts = {item.value: 0 for item in metadata_repo.list_industries(conn)}
    for industry, count in conn.execute(
        "SELECT c.industry, COUNT(*) FROM etfs e JOIN etf_category c ON c.code=e.code "
        "WHERE c.category=? AND c.industry IS NOT NULL GROUP BY c.industry",
        (INDUSTRY_THEME,),
    ):
        if str(industry) in industry_counts:
            industry_counts[str(industry)] = int(count)
    board_counts = {item.value: 0 for item in metadata_repo.list_boards(conn)}
    for board, count in conn.execute(
        "SELECT c.board, COUNT(*) FROM etfs e JOIN etf_category c ON c.code=e.code "
        "WHERE c.board IS NOT NULL GROUP BY c.board"
    ):
        if str(board) in board_counts:
            board_counts[str(board)] = int(count)
    return {
        "total": total,
        "active": active,
        "delisted": delisted,
        "classified": classified,
        "unclassified": max(total - classified, 0),
        "active_classified": active_classified,
        "active_unclassified": max(active - active_classified, 0),
        "category_counts": category_counts,
        "industry_counts": industry_counts,
        "board_counts": board_counts,
    }


def list_categories(
    category: str | None = None,
    industry: str | None = None,
    board: str | None = None,
    q: str | None = None,
    unclassified: bool = False,
    page: int = 1,
    page_size: int = 50,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """返回 ETF 分类管理页读模型：汇总 + 数据库选项定义 + 当前页行。

    `unclassified=True` 只筛选在册且 `etf_category` 无有效 category 的标的，
    与自动分类任务和页面的「在册未分类」口径一致。
    """
    conn = conn or get_conn()
    metadata_repo.ensure_metadata_schema(conn)
    category_defs = metadata_repo.list_categories(conn)
    industry_defs = metadata_repo.list_industries(conn)
    board_defs = metadata_repo.board_definitions(conn)
    category_by_value = {item.value: item for item in category_defs}
    industry_by_value = {item.value: item for item in industry_defs}
    board_by_value = {item["value"]: item for item in board_defs}
    if category is not None and category not in category_by_value:
        raise ValueError(f"未知分类: {category}")
    if industry is not None and industry not in industry_by_value:
        raise ValueError(f"未知行业: {industry}")
    if board is not None and board not in board_by_value:
        raise ValueError(f"未知宽基板块: {board}")
    if page < 1:
        raise ValueError("page 必须大于等于 1")
    if page_size < 1 or page_size > 200:
        raise ValueError("page_size 需在 1-200 之间")
    rows = _rows(conn, category, industry, board, q, unclassified, category_by_value, industry_by_value, board_by_value)
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]
    return {
        "summary": summary(conn),
        "categories": [item.to_dict() for item in category_defs],
        "industries": [item.to_dict() for item in industry_defs],
        "boards": board_defs,
        "rows": page_rows,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def list_unclassified_active(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    """返回在册但尚无分类关联的 ETF（名称/类型/上市日/跟踪指数），按代码排序。

    只描述当前清单与分类缺失事实，不做分类判断；供自动分类定时任务读取待分析标的。
    """
    conn = conn or get_conn()
    rows = conn.execute(
        "SELECT e.code, e.name, e.fund_type, e.list_date, e.track_index "
        "FROM etfs e LEFT JOIN etf_category c ON c.code=e.code "
        "WHERE e.status='active' AND c.code IS NULL ORDER BY e.code"
    ).fetchall()
    return [
        {
            "code": str(row[0]),
            "name": str(row[1] or ""),
            "fund_type": str(row[2]) if row[2] is not None else None,
            "list_date": str(row[3])[:10] if row[3] else None,
            "track_index": str(row[4]) if row[4] is not None else None,
        }
        for row in rows
    ]


def category_codes(category: str, conn: sqlite3.Connection) -> list[str]:
    """返回静态清单中指定分类的 ETF 代码。"""
    rows = conn.execute(
        "SELECT code FROM etf_category WHERE category=? ORDER BY code",
        (category,),
    ).fetchall()
    return [str(row[0]) for row in rows]


def category_labels() -> dict[str, str]:
    return {item["value"]: item["label"] for item in CATEGORIES}


def industry_theme_codes(conn: sqlite3.Connection) -> list[str]:
    return category_codes(INDUSTRY_THEME, conn)


def _classified(conn: sqlite3.Connection) -> tuple[int, int]:
    classified = int(
        conn.execute(
            "SELECT COUNT(*) FROM etfs e JOIN etf_category c ON c.code=e.code "
            "WHERE c.category IS NOT NULL AND TRIM(c.category) <> ''"
        ).fetchone()[0]
        or 0
    )
    active_classified = int(
        conn.execute(
            "SELECT COUNT(*) FROM etfs e JOIN etf_category c ON c.code=e.code "
            "WHERE e.status='active' AND c.category IS NOT NULL AND TRIM(c.category) <> ''"
        ).fetchone()[0]
        or 0
    )
    return classified, active_classified


def _rows(
    conn: sqlite3.Connection,
    category: str | None,
    industry: str | None,
    board: str | None,
    q: str | None,
    unclassified: bool,
    category_by_value: dict,
    industry_by_value: dict,
    board_by_value: dict,
) -> list[dict[str, Any]]:
    exposure_by_code = _load_exposures(conn)
    rows: list[dict[str, Any]] = []
    for row in conn.execute(
        "SELECT e.code, e.name, e.fund_type, e.status, e.list_date, e.last_seen_at, "
        "e.delisted_at, c.category, c.industry, c.board "
        "FROM etfs e LEFT JOIN etf_category c ON c.code=e.code ORDER BY e.code"
    ):
        code = str(row[0])
        name = str(row[1]) if row[1] is not None else ""
        status_value = str(row[3])
        raw_category = row[7]
        category_value = str(raw_category).strip() if raw_category is not None and str(raw_category).strip() else None
        industry_value = str(row[8]) if row[8] is not None else None
        board_value = str(row[9]) if row[9] is not None else None
        if unclassified and (status_value != "active" or category_value is not None):
            continue
        if category and category_value != category:
            continue
        if industry and industry_value != industry:
            continue
        if board and board_value != board:
            continue
        if q:
            needle = q.strip().lower()
            if needle and needle not in code.lower() and needle not in name.lower():
                continue
        rows.append(
            _view(
                row,
                category_value,
                industry_value,
                board_value,
                category_by_value,
                industry_by_value,
                board_by_value,
                exposure_by_code,
            )
        )
    return rows


def _view(
    row: Any,
    category_value: str | None,
    industry_value: str | None,
    board_value: str | None,
    category_by_value: dict,
    industry_by_value: dict,
    board_by_value: dict,
    exposure_by_code: dict,
) -> dict[str, Any]:
    code, name, status_value = str(row[0]), str(row[1] or ""), str(row[3])
    exposures = _exposures(exposure_by_code, code, industry_value, category_value, industry_by_value)
    return {
        "exposures": exposures,
        "code": code,
        "name": name,
        "fund_type": str(row[2]) if row[2] is not None else None,
        "status": status_value,
        "list_date": row[4],
        "last_seen_at": row[5],
        "delisted_at": row[6],
        "category": category_value,
        "category_label": (
            category_by_value[category_value].label
            if category_value and category_value in category_by_value
            else category_value
        ),
        "industry": industry_value,
        "industry_label": (
            industry_by_value[industry_value].label
            if industry_value and industry_value in industry_by_value
            else industry_value
        ),
        "board": board_value,
        "board_label": (
            board_by_value[board_value]["label"] if board_value and board_value in board_by_value else board_value
        ),
    }


def _exposures(
    exposure_by_code: dict, code: str, industry_value: str | None, category_value: str | None, industry_by_value: dict
) -> list:
    weights = exposure_by_code.get(code) or (
        {industry_value: 1.0} if category_value == INDUSTRY_THEME and industry_value else {}
    )
    exposures = (
        [
            {
                "industry": exp_industry,
                "label": (industry_by_value[exp_industry].label if exp_industry in industry_by_value else exp_industry),
                "weight": round(exp_weight, 6),
                "is_primary": exp_industry == industry_value,
            }
            for exp_industry, exp_weight in sorted(weights.items(), key=lambda item: (-item[1], item[0]))
        ]
        if category_value == INDUSTRY_THEME
        else []
    )
    return exposures


def _load_exposures(conn: sqlite3.Connection) -> dict[str, dict[str, float]]:
    exposure_by_code: dict[str, dict[str, float]] = {}
    try:
        for exp_row in conn.execute("SELECT code, industry, weight FROM etf_industry_exposure"):
            exposure_by_code.setdefault(str(exp_row[0]), {})[str(exp_row[1])] = float(exp_row[2])
    except sqlite3.Error:
        exposure_by_code = {}
    return exposure_by_code
