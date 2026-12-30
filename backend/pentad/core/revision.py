"""数据库事务中单调递增的版本标记。Windows 上同一计时刻度内可以写入多次。"""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime

from pentad.core.schema import T_APP_META


def bump(conn: sqlite3.Connection, key: str) -> str:
    """写锁内递增，即使物理时钟回拨也不能复用上一次版本。"""
    conn.execute(
        f"""INSERT INTO {T_APP_META}(key,value,updated_at) VALUES(?,?,?)
        ON CONFLICT(key) DO UPDATE SET
        value=CAST(MAX(CAST({T_APP_META}.value AS INTEGER)+1,CAST(excluded.value AS INTEGER)) AS TEXT),
        updated_at=excluded.updated_at""",
        (key, str(time.time_ns()), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    return str(conn.execute(f"SELECT value FROM {T_APP_META} WHERE key=?", (key,)).fetchone()[0])
