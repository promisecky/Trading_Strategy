"""ETF 静态分类清单：代码库 CSV 快照的读取、落库迁移与只读读模型。

分类不再由名称/类型规则生成，也没有“待标记/已确认”状态。唯一事实源是
`marketdata/etf_categories_static.csv`；`ensure_category_schema` 负责把旧库的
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
from pentad.finance.marketdata.categories import (
    BOARD_AFFILIATION_CATEGORIES,
    BOARD_VALUES,
    CATEGORY_VALUES,
    INDUSTRY_THEME,
    INDUSTRY_VALUES,
)
from pentad.finance.marketdata.repositories import metadata as metadata_repo

from .category_views import (
    category_codes,
    category_labels,
    industry_theme_codes,
    list_categories,
    list_unclassified_active,
    summary,
)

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
    rows = conn.execute("SELECT code, category, industry, board FROM etf_category").fetchall()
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
        conn.execute("CREATE INDEX IF NOT EXISTS idx_etf_category_category ON etf_category (category)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_etf_category_industry ON etf_category (industry)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_etf_category_board ON etf_category (board)")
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
    desired = {item.code: item for item in load_static_categories() if item.code in etf_codes}
    existing_codes = {str(row[0]) for row in conn.execute("SELECT code FROM etf_category")}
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
                from pentad.finance.marketdata.changes import record_change

                record_change(
                    conn,
                    source="category",
                    repair_from="2015-01-01",
                    change_date=_now()[:10],
                    detail=f"ETF 分类补充: 新增 {len(inserted)} 只: {', '.join(inserted[:10])}",
                )
    from pentad.finance.marketdata.repositories import exposures as exposure_repo

    exposure_result = exposure_repo.sync_static_exposures(conn)
    _exposure_revision(conn, exposure_result)
    return {
        "synced": len(desired),
        "inserted": len(inserted),
        "updated": 0,
        "removed": 0,
        "changed": len(inserted),
        "exposures": exposure_result,
    }


def _exposure_revision(conn: sqlite3.Connection, exposure_result: dict[str, Any]) -> None:
    if exposure_result.get("changed"):
        with conn:
            _bump_revision(conn)
            from pentad.finance.marketdata.changes import record_change

            record_change(
                conn,
                source="category",
                repair_from="2015-01-01",
                change_date=_now()[:10],
                detail=(f"ETF 行业暴露补充: 新增 {exposure_result['inserted']} 只"),
            )


__all__ = [
    "CATEGORY_REVISION_KEY",
    "STATIC_CATEGORIES_PATH",
    "StaticCategory",
    "category_codes",
    "category_labels",
    "category_revision",
    "ensure_category_schema",
    "industry_theme_codes",
    "list_categories",
    "list_unclassified_active",
    "load_static_categories",
    "summary",
    "sync_static_categories",
]
