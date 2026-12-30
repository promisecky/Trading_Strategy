"""quality 域 schema：`etf_data_change` 变化审计表（表名字典）。"""

from __future__ import annotations

import sqlite3

T_ETF_DATA_CHANGE = "etf_data_change"

SCHEMA = f"""
-- 原始数据补丁/复权/折算/分类引起的历史变化日志：供自检与自动派生修复消费。
CREATE TABLE IF NOT EXISTS {T_ETF_DATA_CHANGE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    code TEXT,
    change_date TEXT,
    repair_from TEXT NOT NULL,
    detail TEXT,
    detected_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    repaired_at TEXT,
    repaired_until TEXT
);
CREATE INDEX IF NOT EXISTS idx_etf_data_change_status ON {T_ETF_DATA_CHANGE} (status, repair_from);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
