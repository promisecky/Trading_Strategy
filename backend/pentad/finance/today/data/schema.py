"""今日数据 schema：today_snapshot / today_day。"""

from __future__ import annotations

import sqlite3

SCHEMA = """

CREATE TABLE IF NOT EXISTS today_snapshot (
    trade_date TEXT NOT NULL,
    snapshot_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload BLOB NOT NULL,
    generated_at TEXT NOT NULL,
    PRIMARY KEY (trade_date, snapshot_at, kind)
);
CREATE INDEX IF NOT EXISTS idx_today_snapshot_kind ON today_snapshot (kind, trade_date, snapshot_at);
CREATE TABLE IF NOT EXISTS today_day (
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
