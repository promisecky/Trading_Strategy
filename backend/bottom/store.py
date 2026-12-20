"""寻底策略存储层: bottom_index 双指数日表 + bottom_meta 元信息。"""

from __future__ import annotations

from collections.abc import Sequence

from base.store.database import get_connection


def upsert_index(rows: Sequence[tuple[str, float | None, float | None]]) -> int:
    """rows=[(date, eq_close, bond_close)]; 空值列保留库中旧值(COALESCE)。"""
    if not rows:
        return 0
    conn = get_connection()
    try:
        conn.executemany(
            """
            INSERT INTO bottom_index(date, eq_close, bond_close) VALUES (?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                eq_close = COALESCE(excluded.eq_close, eq_close),
                bond_close = COALESCE(excluded.bond_close, bond_close)
            """,
            rows,
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def get_series() -> tuple[list[str], list[float], list[float]]:
    """双列齐备的交易日序列(按日期升序)。"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT date, eq_close, bond_close FROM bottom_index "
            "WHERE eq_close IS NOT NULL AND bond_close IS NOT NULL ORDER BY date"
        ).fetchall()
    finally:
        conn.close()
    return [r["date"] for r in rows], [r["eq_close"] for r in rows], [r["bond_close"] for r in rows]


def last_date(column: str = "eq_close") -> str | None:
    assert column in ("eq_close", "bond_close")
    conn = get_connection()
    try:
        row = conn.execute(f"SELECT MAX(date) AS d FROM bottom_index WHERE {column} IS NOT NULL").fetchone()
    finally:
        conn.close()
    return row["d"] if row else None


def row_count() -> int:
    conn = get_connection()
    try:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM bottom_index WHERE eq_close IS NOT NULL AND bond_close IS NOT NULL"
        ).fetchone()["c"]
    finally:
        conn.close()


def set_meta(key: str, value: str) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO bottom_meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_at=datetime('now','localtime')",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def get_meta(key: str) -> str | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM bottom_meta WHERE key=?", (key,)).fetchone()
    finally:
        conn.close()
    return row["value"] if row else None
