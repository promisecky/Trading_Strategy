"""today 域 schema：today_snapshot / today_day（统一模板：表名字典 + DDL + ensure）。"""

from __future__ import annotations

import sqlite3

# ---- 表名字典 ----
T_TODAY_SNAPSHOT = "today_snapshot"
T_TODAY_DAY = "today_day"

# ---- 建表 DDL ----
SCHEMA = f"""

CREATE TABLE IF NOT EXISTS {T_TODAY_SNAPSHOT} (
    trade_date TEXT NOT NULL,
    snapshot_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload BLOB NOT NULL,
    generated_at TEXT NOT NULL,
    PRIMARY KEY (trade_date, snapshot_at, kind)
);
CREATE INDEX IF NOT EXISTS idx_today_snapshot_kind ON {T_TODAY_SNAPSHOT} (kind, trade_date, snapshot_at);
CREATE TABLE IF NOT EXISTS {T_TODAY_DAY} (
    trade_date TEXT PRIMARY KEY,
    phase TEXT NOT NULL,
    status TEXT NOT NULL,
    event_status TEXT,
    snapshot_at TEXT NOT NULL,
    payload BLOB NOT NULL,
    last_error TEXT,
    finalized_at TEXT,
    settled_at TEXT,
    updated_at TEXT NOT NULL
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
