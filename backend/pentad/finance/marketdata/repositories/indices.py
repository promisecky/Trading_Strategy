"""indices / index_daily 指数元数据与日线读写。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.core.db import get_conn

_UPSERT_SQL = """
INSERT INTO index_daily (date, code, open, close, high, low, volume, amount_yi, cons_number, pe)
VALUES (:date, :code, :open, :close, :high, :low, :volume, :amount_yi, :cons_number, :pe)
ON CONFLICT(date, code) DO UPDATE SET
    open=COALESCE(excluded.open, open),
    close=COALESCE(excluded.close, close),
    high=COALESCE(excluded.high, high),
    low=COALESCE(excluded.low, low),
    volume=COALESCE(excluded.volume, volume),
    amount_yi=COALESCE(excluded.amount_yi, amount_yi),
    cons_number=COALESCE(excluded.cons_number, cons_number),
    pe=COALESCE(excluded.pe, pe)
"""


def upsert_rows(code: str, name: str | None, rows: list[dict]) -> int:
    """写入某指数日线并更新简称; 缺字段不清空已有值。返回写入条数。"""
    conn = get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conn:
        if name:
            conn.execute(
                """
                INSERT INTO indices (code, name, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    name=COALESCE(excluded.name, indices.name), updated_at=excluded.updated_at
                """,
                (code, name, now),
            )
        if rows:
            conn.executemany(
                _UPSERT_SQL,
                [
                    {
                        "date": r["date"],
                        "code": code,
                        "open": r.get("open"),
                        "close": r.get("close"),
                        "high": r.get("high"),
                        "low": r.get("low"),
                        "volume": r.get("volume"),
                        "amount_yi": r.get("amount_yi"),
                        "cons_number": r.get("cons_number"),
                        "pe": r.get("pe"),
                    }
                    for r in rows
                ],
            )
    return len(rows)


def stats_per_code() -> dict[str, tuple[str, str, int]]:
    """{code: (最早日期, 最新日期, 行数)}, 增量回填从最新日次日开始。"""
    return {
        r["code"]: (r["f"], r["l"], r["n"])
        for r in get_conn().execute(
            "SELECT code, MIN(date) AS f, MAX(date) AS l, COUNT(*) AS n FROM index_daily GROUP BY code"
        )
    }


def coverage(code: str) -> dict[str, Any]:
    row = (
        get_conn()
        .execute(
            "SELECT MIN(date) AS first_date, MAX(date) AS last_date, COUNT(*) AS n FROM index_daily WHERE code=?",
            (code,),
        )
        .fetchone()
    )
    return {"first_date": row["first_date"], "last_date": row["last_date"], "rows": row["n"]}


def history(code: str, limit: int = 800) -> list[dict]:
    rows = (
        get_conn()
        .execute(
            "SELECT date, open, close, high, low, volume, amount_yi, cons_number, pe "
            "FROM index_daily WHERE code=? ORDER BY date DESC LIMIT ?",
            (code, limit),
        )
        .fetchall()
    )
    return [dict(r) for r in reversed(rows)]


def history_until(code: str, end: str, limit: int = 120) -> list[dict]:
    """截止 end 的最近 limit 根(时点回放用, 绝不返回 end 之后的行)。"""
    rows = (
        get_conn()
        .execute(
            "SELECT date, open, close, high, low, volume, amount_yi, cons_number, pe "
            "FROM index_daily WHERE code=? AND date<=? ORDER BY date DESC LIMIT ?",
            (code, end, limit),
        )
        .fetchall()
    )
    return [dict(r) for r in reversed(rows)]
