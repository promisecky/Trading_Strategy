"""SQLite 连接（新架构）。

core 只负责连接与 PRAGMA；业务表由各模块的 schema.py 创建，组合根按依赖顺序调用。
"""

from __future__ import annotations

import sqlite3
import threading

from pentad.core.config import DB_PATH, HOME

_local = threading.local()


def get_conn() -> sqlite3.Connection:
    """每线程独立连接；WAL 允许读写并发，busy_timeout 处理短暂写锁。"""
    conn: sqlite3.Connection | None = getattr(_local, "conn", None)
    if conn is None:
        HOME.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        _local.conn = conn
    return conn
