"""数据水位：每类事实最后成功写入的日期。

任务成功后才推进水位；失败时保持旧值，Ops 页面据此显示滞后。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

DATASETS = (
    "calendar",
    "etf_daily",
    "shares",
    "macro",
    "ranking_attack",
    "ranking_defense",
    "allweather",
)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def set_watermark(conn: sqlite3.Connection, dataset: str, last_date: str | None) -> None:
    with conn:
        conn.execute(
            "INSERT INTO pipeline_watermark (dataset, last_date, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(dataset) DO UPDATE SET last_date=excluded.last_date, updated_at=excluded.updated_at",
            (dataset, last_date, _now()),
        )


def _max(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> str | None:
    row = conn.execute(sql, params).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def derived_watermarks(conn: sqlite3.Connection) -> dict[str, str | None]:
    """从事实表推导水位；用于首次启动或水位表缺失时的兜底。"""
    return {
        "calendar": _max(conn, "SELECT MAX(date) FROM trade_calendar WHERE date <= date('now','localtime')"),
        "etf_daily": _max(conn, "SELECT MAX(date) FROM etf_daily"),
        "shares": _max(conn, "SELECT MAX(date) FROM etf_shares"),
        "macro": _max(conn, "SELECT MAX(signal_date) FROM fact_macro_daily"),
        "ranking_attack": _max(
            conn,
            "SELECT MAX(signal_date) FROM ranking_run WHERE strategy='attack' AND status IN ('ok','empty')",
        ),
        "ranking_defense": _max(
            conn,
            "SELECT MAX(signal_date) FROM ranking_run WHERE strategy='defense' AND status IN ('ok','empty')",
        ),
        "allweather": _max(conn, "SELECT MAX(date) FROM allweather_state_daily"),
    }


def effective_watermarks(conn: sqlite3.Connection) -> dict[str, str | None]:
    stored = {
        str(row["dataset"]): str(row["last_date"])[:10] if row["last_date"] else None
        for row in conn.execute("SELECT dataset, last_date FROM pipeline_watermark")
    }
    derived = derived_watermarks(conn)
    return {dataset: stored.get(dataset) or derived.get(dataset) for dataset in DATASETS}


def refresh_watermarks(conn: sqlite3.Connection) -> dict[str, str | None]:
    """任务成功后按事实表刷新所有水位。"""
    watermarks = derived_watermarks(conn)
    for dataset, last_date in watermarks.items():
        set_watermark(conn, dataset, last_date)
    return watermarks
