"""数据库事务中单调递增的版本标记。Windows 上同一计时刻度内可以写入多次。"""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime


def bump(conn: sqlite3.Connection, key: str) -> str:
    """写锁内递增，即使物理时钟回拨也不能复用上一次版本。"""
    conn.execute(
        """INSERT INTO app_meta(key,value,updated_at) VALUES(?,?,?)
        ON CONFLICT(key) DO UPDATE SET
        value=CAST(MAX(CAST(app_meta.value AS INTEGER)+1,CAST(excluded.value AS INTEGER)) AS TEXT),
        updated_at=excluded.updated_at""",
        (key, str(time.time_ns()), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    return str(conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()[0])
