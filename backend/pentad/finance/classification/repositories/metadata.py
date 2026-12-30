"""ETF 分类元数据（分类/行业/板块选项与板块关联行业）的数据库管理与默认播种。

代码常量只作为首次建库的默认值；运行期网页 CRUD 读写本模块对应的四张表，
分类、暴露与板块关联的读取方均从这里获取当前生效的选项定义。
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.classification.categories import (
    BOARD_AFFILIATION_CATEGORIES,
    BOARD_LINKED_INDUSTRIES,
    BOARDS,
    CATEGORIES,
    INDUSTRIES,
)
from pentad.finance.quality.changes import bump_category_revision

METADATA_SEED_KEY = "etf_classification_metadata_seeded"
OPTION_KINDS = ("category", "industry", "board")
_VALUE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_TABLE_BY_KIND = {
    "category": "etf_category_option",
    "industry": "etf_industry_option",
    "board": "etf_board_option",
}


@dataclass(frozen=True)
class CategoryOption:
    value: str
    label: str
    description: str
    sort_order: int
    allow_industry: bool
    allow_board: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "label": self.label,
            "description": self.description,
            "sort_order": self.sort_order,
            "allow_industry": self.allow_industry,
            "allow_board": self.allow_board,
        }


@dataclass(frozen=True)
class IndustryOption:
    value: str
    label: str
    description: str
    sort_order: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "label": self.label,
            "description": self.description,
            "sort_order": self.sort_order,
        }


@dataclass(frozen=True)
class BoardOption:
    value: str
    label: str
    description: str
    sort_order: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "label": self.label,
            "description": self.description,
            "sort_order": self.sort_order,
        }


def _now() -> str:
    from datetime import datetime

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    try:
        row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row and row[0] is not None else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, _now()),
    )


def ensure_metadata_schema(conn: sqlite3.Connection) -> None:
    """建表并在首次部署时写入默认选项/板块关联；之后保留数据库中的编辑结果。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS etf_category_option (
            value TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 100,
            allow_industry INTEGER NOT NULL DEFAULT 0,
            allow_board INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS etf_industry_option (
            value TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 100
        );
        CREATE TABLE IF NOT EXISTS etf_board_option (
            value TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 100
        );
        CREATE TABLE IF NOT EXISTS etf_board_industry_link (
            board TEXT NOT NULL,
            industry TEXT NOT NULL,
            PRIMARY KEY (board, industry)
        );
        CREATE INDEX IF NOT EXISTS idx_etf_board_industry_industry
            ON etf_board_industry_link (industry);
        """
    )
    if _meta_get(conn, METADATA_SEED_KEY) is not None:
        return
    with conn:
        for index, item in enumerate(CATEGORIES):
            conn.execute(
                "INSERT OR IGNORE INTO etf_category_option "
                "(value, label, description, sort_order, allow_industry, allow_board) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    item["value"],
                    item["label"],
                    item["description"],
                    (index + 1) * 10,
                    1 if item["value"] == "industry_theme" else 0,
                    1 if item["value"] in BOARD_AFFILIATION_CATEGORIES else 0,
                ),
            )
        for index, item in enumerate(INDUSTRIES):
            conn.execute(
                "INSERT OR IGNORE INTO etf_industry_option "
                "(value, label, description, sort_order) VALUES (?, ?, ?, ?)",
                (item["value"], item["label"], item["description"], (index + 1) * 10),
            )
        for index, item in enumerate(BOARDS):
            conn.execute(
                "INSERT OR IGNORE INTO etf_board_option "
                "(value, label, description, sort_order) VALUES (?, ?, ?, ?)",
                (item["value"], item["label"], item["description"], (index + 1) * 10),
            )
        for board, linked in BOARD_LINKED_INDUSTRIES.items():
            for industry in linked:
                conn.execute(
                    "INSERT OR IGNORE INTO etf_board_industry_link (board, industry) "
                    "VALUES (?, ?)",
                    (board, industry),
                )
        _meta_set(conn, METADATA_SEED_KEY, _now())


def _rows_to_categories(rows: list[sqlite3.Row]) -> list[CategoryOption]:
    return [
        CategoryOption(
            value=str(row[0]),
            label=str(row[1]),
            description=str(row[2] or ""),
            sort_order=int(row[3]),
            allow_industry=bool(row[4]),
            allow_board=bool(row[5]),
        )
        for row in rows
    ]


def _rows_to_industries(rows: list[sqlite3.Row]) -> list[IndustryOption]:
    return [
        IndustryOption(
            value=str(row[0]),
            label=str(row[1]),
            description=str(row[2] or ""),
            sort_order=int(row[3]),
        )
        for row in rows
    ]


def _rows_to_boards(rows: list[sqlite3.Row]) -> list[BoardOption]:
    return [
        BoardOption(
            value=str(row[0]),
            label=str(row[1]),
            description=str(row[2] or ""),
            sort_order=int(row[3]),
        )
        for row in rows
    ]


def list_categories(conn: sqlite3.Connection | None = None) -> list[CategoryOption]:
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    rows = conn.execute(
        "SELECT value, label, description, sort_order, allow_industry, allow_board "
        "FROM etf_category_option ORDER BY sort_order, value"
    ).fetchall()
    return _rows_to_categories(rows)


def list_industries(conn: sqlite3.Connection | None = None) -> list[IndustryOption]:
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    rows = conn.execute(
        "SELECT value, label, description, sort_order FROM etf_industry_option "
        "ORDER BY sort_order, value"
    ).fetchall()
    return _rows_to_industries(rows)


def list_boards(conn: sqlite3.Connection | None = None) -> list[BoardOption]:
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    rows = conn.execute(
        "SELECT value, label, description, sort_order FROM etf_board_option "
        "ORDER BY sort_order, value"
    ).fetchall()
    return _rows_to_boards(rows)


def category_map(conn: sqlite3.Connection | None = None) -> dict[str, CategoryOption]:
    return {item.value: item for item in list_categories(conn)}


def industry_map(conn: sqlite3.Connection | None = None) -> dict[str, IndustryOption]:
    return {item.value: item for item in list_industries(conn)}


def board_map(conn: sqlite3.Connection | None = None) -> dict[str, BoardOption]:
    return {item.value: item for item in list_boards(conn)}


def board_links(conn: sqlite3.Connection | None = None) -> dict[str, tuple[str, ...]]:
    """返回 board → 关联行业（按行业排序权重）；无关联的 board 返回空元组。"""
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    grouped: dict[str, list[str]] = {item.value: [] for item in list_boards(conn)}
    for row in conn.execute(
        "SELECT l.board, l.industry FROM etf_board_industry_link l "
        "LEFT JOIN etf_industry_option i ON i.value=l.industry "
        "ORDER BY COALESCE(i.sort_order, 999), l.industry"
    ):
        board = str(row[0])
        if board in grouped:
            grouped[board].append(str(row[1]))
    return {board: tuple(industries) for board, industries in grouped.items()}


def board_definitions(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    """读模型：板块定义 + 关联行业（含 label），供 API/页面展示。"""
    conn = conn or get_conn()
    industries = industry_map(conn)
    links = board_links(conn)
    out: list[dict[str, Any]] = []
    for item in list_boards(conn):
        entry = item.to_dict()
        entry["linked_industries"] = [
            {"value": code, "label": industries[code].label if code in industries else code}
            for code in links.get(item.value, ())
        ]
        out.append(entry)
    return out


def _validate_value(value: str) -> str:
    text = str(value or "").strip()
    if not _VALUE_PATTERN.fullmatch(text):
        raise ValueError("value 需以小写字母开头，仅包含小写字母/数字/下划线")
    return text


def _validate_payload(kind: str, payload: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    if kind not in OPTION_KINDS:
        raise ValueError("kind 仅支持 category/industry/board")
    label = payload.get("label")
    if not partial and (label is None or not str(label).strip()):
        raise ValueError("label 不能为空")
    result: dict[str, Any] = {}
    if label is not None:
        text = str(label).strip()
        if not text:
            raise ValueError("label 不能为空")
        result["label"] = text
    if "description" in payload:
        result["description"] = str(payload.get("description") or "").strip()
    if "sort_order" in payload and payload.get("sort_order") is not None:
        result["sort_order"] = int(payload["sort_order"])
    if kind == "category":
        if "allow_industry" in payload:
            result["allow_industry"] = 1 if payload["allow_industry"] else 0
        if "allow_board" in payload:
            result["allow_board"] = 1 if payload["allow_board"] else 0
    return result


def create_option(kind: str, payload: dict[str, Any], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """新增分类/行业/板块下拉选项并返回落库后的完整结构。

    `kind` 仅接受 category/industry/board；`value` 需满足小写标识符规则且不可重复，
    `label` 必填，分类可带 allow_industry/allow_board。只写元数据表，不改分类关联，
    因此不递增派生版本；失败抛 ValueError（未知 kind、格式非法或重复）。
    """
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    if kind not in OPTION_KINDS:
        raise ValueError("kind 仅支持 category/industry/board")
    value = _validate_value(str(payload.get("value") or ""))
    fields = _validate_payload(kind, payload)
    table = _TABLE_BY_KIND[kind]
    exists = conn.execute(f"SELECT 1 FROM {table} WHERE value=?", (value,)).fetchone()
    if exists is not None:
        raise ValueError(f"选项已存在: {value}")
    with conn:
        if kind == "category":
            conn.execute(
                "INSERT INTO etf_category_option "
                "(value, label, description, sort_order, allow_industry, allow_board) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    value,
                    fields["label"],
                    fields.get("description", ""),
                    fields.get("sort_order", 100),
                    fields.get("allow_industry", 0),
                    fields.get("allow_board", 1),
                ),
            )
        else:
            conn.execute(
                f"INSERT INTO {table} (value, label, description, sort_order) VALUES (?, ?, ?, ?)",
                (
                    value,
                    fields["label"],
                    fields.get("description", ""),
                    fields.get("sort_order", 100),
                ),
            )
    return next(item for item in _list_by_kind(kind, conn) if item["value"] == value)


def update_option(
    kind: str, value: str, payload: dict[str, Any], conn: sqlite3.Connection | None = None
) -> dict[str, Any]:
    """修改已有下拉选项的标签、描述、排序或分类的行业/板块开关。

    `value` 为主键不可改名；只更新传入字段，仅写元数据表，不触碰分类版本与派生历史。
    选项不存在、kind 非法、字段为空时抛 ValueError。
    """
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    if kind not in OPTION_KINDS:
        raise ValueError("kind 仅支持 category/industry/board")
    table = _TABLE_BY_KIND[kind]
    exists = conn.execute(f"SELECT 1 FROM {table} WHERE value=?", (value,)).fetchone()
    if exists is None:
        raise ValueError(f"选项不存在: {value}")
    fields = _validate_payload(kind, payload, partial=True)
    if not fields:
        raise ValueError("没有可更新字段")
    assignments = ", ".join(f"{key}=?" for key in fields)
    with conn:
        conn.execute(
            f"UPDATE {table} SET {assignments} WHERE value=?",
            (*fields.values(), value),
        )
    return next(item for item in _list_by_kind(kind, conn) if item["value"] == value)


def _list_by_kind(kind: str, conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if kind == "category":
        return [item.to_dict() for item in list_categories(conn)]
    if kind == "industry":
        return [item.to_dict() for item in list_industries(conn)]
    return [item.to_dict() for item in list_boards(conn)]


def _usage_count(conn: sqlite3.Connection, kind: str, value: str) -> tuple[int, str]:
    if kind == "category":
        count = conn.execute(
            "SELECT COUNT(*) FROM etf_category WHERE category=?", (value,)
        ).fetchone()[0]
        return int(count), "ETF 分类关联"
    if kind == "industry":
        primary = conn.execute(
            "SELECT COUNT(*) FROM etf_category WHERE industry=?", (value,)
        ).fetchone()[0]
        exposure = conn.execute(
            "SELECT COUNT(*) FROM etf_industry_exposure WHERE industry=?", (value,)
        ).fetchone()[0]
        links = conn.execute(
            "SELECT COUNT(*) FROM etf_board_industry_link WHERE industry=?", (value,)
        ).fetchone()[0]
        return int(primary) + int(exposure) + int(links), "主行业/行业暴露/板块关联"
    boards = conn.execute(
        "SELECT COUNT(*) FROM etf_category WHERE board=?", (value,)
    ).fetchone()[0]
    links = conn.execute(
        "SELECT COUNT(*) FROM etf_board_industry_link WHERE board=?", (value,)
    ).fetchone()[0]
    return int(boards) + int(links), "ETF 板块归属/关联行业"


def delete_option(kind: str, value: str, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """删除未被引用的分类/行业/板块下拉选项。

    删除前检查 ETF 分类关联、行业暴露与板块关联行业引用；仍被引用时抛 ValueError，
    不级联删除业务数据。删除 board 时同步清理其关联行业，只写元数据表。
    """
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    if kind not in OPTION_KINDS:
        raise ValueError("kind 仅支持 category/industry/board")
    table = _TABLE_BY_KIND[kind]
    exists = conn.execute(f"SELECT 1 FROM {table} WHERE value=?", (value,)).fetchone()
    if exists is None:
        raise ValueError(f"选项不存在: {value}")
    count, reason = _usage_count(conn, kind, value)
    if count > 0:
        raise ValueError(f"{value} 仍被 {count} 条{reason}使用，不能删除")
    with conn:
        if kind == "board":
            conn.execute("DELETE FROM etf_board_industry_link WHERE board=?", (value,))
        conn.execute(f"DELETE FROM {table} WHERE value=?", (value,))
    return {"deleted": value}


def set_board_industries(
    board: str, industries: list[str], conn: sqlite3.Connection | None = None
) -> dict[str, Any]:
    """整体替换某板块的关联行业（小宽基拆分联动的行业集合）。

    `industries` 去重并校验为当前行业元数据；与现状相同返回 changed=False 且不写库；
    有变化时在同一事务内替换关联行、递增分类版本并写 etf_data_change 待修复记录，
    之后需重建排名/全天候。未知板块或行业抛 ValueError。
    """
    conn = conn or get_conn()
    ensure_metadata_schema(conn)
    if board not in board_map(conn):
        raise ValueError(f"未知板块: {board}")
    valid = industry_map(conn)
    wanted = []
    for item in industries or []:
        value = str(item or "").strip()
        if value not in valid:
            raise ValueError(f"未知行业: {value}")
        if value not in wanted:
            wanted.append(value)
    old = list(board_links(conn).get(board, ()))
    if old == wanted:
        return {"board": board, "industries": wanted, "changed": False}
    with conn:
        conn.execute("DELETE FROM etf_board_industry_link WHERE board=?", (board,))
        conn.executemany(
            "INSERT INTO etf_board_industry_link (board, industry) VALUES (?, ?)",
            [(board, value) for value in wanted],
        )
        bump_category_revision(
            conn,
            detail=(
                f"ETF 板块关联行业变更: {board}: "
                f"{','.join(old) or '-'} -> {','.join(wanted) or '-'}"
            ),
        )
    return {"board": board, "industries": wanted, "changed": True}
