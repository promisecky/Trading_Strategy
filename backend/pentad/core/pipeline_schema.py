"""调度/运维表：数据水位与任务运行历史。"""

from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS pipeline_watermark (
    dataset TEXT PRIMARY KEY,
    last_date TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ops_task_run (
    id TEXT PRIMARY KEY,
    task_key TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    detail TEXT,
    result_json TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_ops_task_run_key ON ops_task_run (task_key, status);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
