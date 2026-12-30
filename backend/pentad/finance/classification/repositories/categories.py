"""ETF 静态分类清单：代码库 CSV 快照的读取、落库迁移与只读读模型。

分类不再由名称/类型规则生成，也没有“待标记/已确认”状态。唯一事实源是
`classification/etf_categories_static.csv`；`ensure_category_schema` 负责把旧库的
规则表与确认列迁移为静态四列表，`sync_static_categories` 把静态清单同步到
`etf_category`，页面与策略只读这张表。
"""

from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from pentad.core.db import get_conn
from pentad.core.revision import bump
from pentad.finance.classification.categories import (
    BOARD_AFFILIATION_CATEGORIES,
    BOARD_VALUES,
    CATEGORIES,
    CATEGORY_VALUES,
    INDUSTRY_THEME,
    INDUSTRY_VALUES,
)
from pentad.finance.classification.repositories import metadata as metadata_repo

CATEGORY_REVISION_KEY = "etf_category_revision"
STATIC_CATEGORIES_PATH = Path(__file__).resolve().parents[1] / "etf_categories_static.csv"
OBSOLETE_META_KEYS = ("etf_category_bootstrapped_at",)


@dataclass(frozen=True)
class StaticCategory:
    """静态分类清单中的一行：代码、分类、行业与宽基板块归属。"""

    code: str
    category: str
    industry: str | None
    board: str | None


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return str(row[0]) if row else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, _now()),
    )


def _bump_revision(conn: sqlite3.Connection) -> None:
    bump(conn, CATEGORY_REVISION_KEY)


def category_revision(conn: sqlite3.Connection) -> str:
    try:
        return _meta_get(conn, CATEGORY_REVISION_KEY) or ""
    except sqlite3.Error:
        return ""


@lru_cache(maxsize=1)
def load_static_categories(path: str | None = None) -> tuple[StaticCategory, ...]:
    """读取并校验代码库静态分类 CSV；文件内容非法时直接抛错，避免带坏数据启动。"""
    csv_path = Path(path) if path else STATIC_CATEGORIES_PATH
    result: list[StaticCategory] = []
    seen: set[str] = set()
    with csv_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            code = str(row.get("code") or "").strip()
            category = str(row.get("category") or "").strip()
            industry = str(row.get("industry") or "").strip() or None
            board = str(row.get("board") or "").strip() or None
            if not code:
                raise ValueError("静态分类清单存在空代码")
            if code in seen:
                raise ValueError(f"静态分类清单代码重复: {code}")
            if category not in CATEGORY_VALUES:
                raise ValueError(f"{code}: 未知分类 {category}")
            if category == INDUSTRY_THEME:
                if industry not in INDUSTRY_VALUES:
                    raise ValueError(f"{code}: 行业主题缺少合法行业 {industry}")
            elif industry is not None:
                raise ValueError(f"{code}: 非行业主题不应有行业 {industry}")
            if category not in BOARD_AFFILIATION_CATEGORIES:
                if board is not None:
                    raise ValueError(f"{code}: {category} 不应有宽基板块 {board}")
            elif board is not None and board not in BOARD_VALUES:
                raise ValueError(f"{code}: 未知宽基板块 {board}")
            seen.add(code)
            result.append(
                StaticCategory(
                    code=code,
                    category=category,
                    industry=industry,
                    board=board,
                )
            )
    return tuple(result)


def _table_columns(conn: sqlite3.Connection) -> set[str]:
    return {str(row[1]) for row in conn.execute("PRAGMA table_info(etf_category)")}


def _backfill_static_fields(conn: sqlite3.Connection) -> int:
    """旧库迁移用：仅补空行业/空板块，不改已有值与分类。"""
    static_by_code = {item.code: item for item in load_static_categories()}
    rows = conn.execute(
        "SELECT code, category, industry, board FROM etf_category"
    ).fetchall()
    updates: list[tuple[str | None, str | None, str]] = []
    affected = 0
    for row in rows:
        code = str(row[0])
        category = str(row[1]) if row[1] is not None else ""
        industry = str(row[2]) if row[2] not in (None, "") else None
        board = str(row[3]) if row[3] not in (None, "") else None
        static = static_by_code.get(code)
        if static is None:
            continue
        new_industry = industry
        new_board = board
        if category == INDUSTRY_THEME and new_industry is None and static.industry:
            new_industry = static.industry
        if category in BOARD_AFFILIATION_CATEGORIES and new_board is None and static.board:
            new_board = static.board
        if (new_industry, new_board) != (industry, board):
            updates.append((new_industry, new_board, code))
            affected += 1
    if updates:
        with conn:
            conn.executemany(
                "UPDATE etf_category SET industry=?, board=? WHERE code=?",
                updates,
            )
    return affected


def _drop_obsolete_objects(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("DROP TABLE IF EXISTS etf_category_rule")
        try:
            placeholders = ",".join("?" for _ in OBSOLETE_META_KEYS)
            conn.execute(
                f"DELETE FROM app_meta WHERE key IN ({placeholders})",
                OBSOLETE_META_KEYS,
            )
        except sqlite3.Error:
            pass


def ensure_category_schema(conn: sqlite3.Connection) -> int:
    """建表并把旧版分类表迁移为静态四列（code/category/industry/board）。

    旧库若仍带 source/note/confirmed_at/updated_at 或缺少 industry/board，
    会重建为新表并对空行业/空板块用静态清单补齐；该迁移不写变化日志、
    不递增分类版本。规则表 `etf_category_rule` 与播种标记同时清理。
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS etf_category (
            code TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            industry TEXT,
            board TEXT
        );
        """
    )
    columns = _table_columns(conn)
    desired = {"code", "category", "industry", "board"}
    if columns != desired:
        industry_expr = "industry" if "industry" in columns else "NULL"
        board_expr = "board" if "board" in columns else "NULL"
        with conn:
            conn.execute("DROP TABLE IF EXISTS etf_category_static_new")
            conn.execute(
                "CREATE TABLE etf_category_static_new ("
                "code TEXT PRIMARY KEY, category TEXT NOT NULL, industry TEXT, board TEXT)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO etf_category_static_new "
                "(code, category, industry, board) "
                f"SELECT code, category, {industry_expr}, {board_expr} FROM etf_category"
            )
            conn.execute("DROP TABLE etf_category")
            conn.execute("ALTER TABLE etf_category_static_new RENAME TO etf_category")
    with conn:
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_etf_category_category ON etf_category (category)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_etf_category_industry ON etf_category (industry)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_etf_category_board ON etf_category (board)"
        )
    _drop_obsolete_objects(conn)
    return _backfill_static_fields(conn)


def sync_static_categories(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """首次/新代码播种静态分类与行业暴露；已有数据库记录不再被静态文件覆盖。

    现在分类通过网页 CRUD 维护，静态 CSV 只作为默认快照：仅给尚无分类/暴露的
    ETF 补默认值，不回写或删除人工与 Agent 的修改。返回值保留旧字段做兼容。
    """
    conn = conn or get_conn()
    ensure_category_schema(conn)
    metadata_repo.ensure_metadata_schema(conn)
    etf_codes = {str(row[0]) for row in conn.execute("SELECT code FROM etfs")}
    desired = {
        item.code: item for item in load_static_categories() if item.code in etf_codes
    }
    existing_codes = {
        str(row[0]) for row in conn.execute("SELECT code FROM etf_category")
    }
    inserted: list[str] = []
    rows: list[tuple[str, str, str | None, str | None]] = []
    for code, item in desired.items():
        if code in existing_codes:
            continue
        inserted.append(code)
        rows.append((code, item.category, item.industry, item.board))
    if rows:
        with conn:
            conn.executemany(
                "INSERT INTO etf_category (code, category, industry, board) VALUES (?, ?, ?, ?)",
                rows,
            )
        if existing_codes:
            with conn:
                _bump_revision(conn)
                from pentad.finance.quality.changes import record_change

                record_change(
                    conn,
                    source="category",
                    repair_from="2015-01-01",
                    change_date=_now()[:10],
                    detail=f"ETF 分类补充: 新增 {len(inserted)} 只: {', '.join(inserted[:10])}",
                )
    from pentad.finance.classification.repositories import exposures as exposure_repo

    exposure_result = exposure_repo.sync_static_exposures(conn)
    if exposure_result.get("changed"):
        with conn:
            _bump_revision(conn)
            from pentad.finance.quality.changes import record_change

            record_change(
                conn,
                source="category",
                repair_from="2015-01-01",
                change_date=_now()[:10],
                detail=(
                    "ETF 行业暴露补充: "
                    f"新增 {exposure_result['inserted']} 只"
                ),
            )
    return {
        "synced": len(desired),
        "inserted": len(inserted),
        "updated": 0,
        "removed": 0,
        "changed": len(inserted),
        "exposures": exposure_result,
    }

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
    category_counts = {item.value: 0 for item in metadata_repo.list_categories(conn)}
    for category, count in conn.execute(
        "SELECT c.category, COUNT(*) FROM etfs e JOIN etf_category c ON c.code=e.code "
        "GROUP BY c.category"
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
    exposure_by_code: dict[str, dict[str, float]] = {}
    try:
        for exp_row in conn.execute(
            "SELECT code, industry, weight FROM etf_industry_exposure"
        ):
            exposure_by_code.setdefault(str(exp_row[0]), {})[str(exp_row[1])] = float(exp_row[2])
    except sqlite3.Error:
        exposure_by_code = {}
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
        category_value = (
            str(raw_category).strip()
            if raw_category is not None and str(raw_category).strip()
            else None
        )
        industry_value = str(row[8]) if row[8] is not None else None
        board_value = str(row[9]) if row[9] is not None else None
        if unclassified:
            if status_value != "active" or category_value is not None:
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
        weights = exposure_by_code.get(code) or (
            {industry_value: 1.0} if category_value == INDUSTRY_THEME and industry_value else {}
        )
        exposures = [
            {
                "industry": exp_industry,
                "label": (
                    industry_by_value[exp_industry].label
                    if exp_industry in industry_by_value
                    else exp_industry
                ),
                "weight": round(exp_weight, 6),
                "is_primary": exp_industry == industry_value,
            }
            for exp_industry, exp_weight in sorted(
                weights.items(), key=lambda item: (-item[1], item[0])
            )
        ] if category_value == INDUSTRY_THEME else []
        rows.append(
            {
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
                    board_by_value[board_value]["label"]
                    if board_value and board_value in board_by_value
                    else board_value
                ),
            }
        )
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
