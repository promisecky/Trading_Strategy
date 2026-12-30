"""calendar 域 schema：trade_calendar（统一模板：表名字典 + DDL + ensure）。"""

from __future__ import annotations

import sqlite3

# ---- 表名字典 ----
T_TRADE_CALENDAR = "trade_calendar"

# ---- 建表 DDL ----
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {T_TRADE_CALENDAR} (
    date TEXT PRIMARY KEY
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
