"""共享内核 schema：元数据表（qfq 版本等）。"""

from __future__ import annotations

import sqlite3

# ---- 表名字典 ----
T_APP_META = "app_meta"

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {T_APP_META} (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
