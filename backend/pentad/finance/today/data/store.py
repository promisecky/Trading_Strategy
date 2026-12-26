"""今日快照写入：today_snapshot（压缩 JSON）。"""

from __future__ import annotations

import json
import sqlite3
import zlib
from datetime import datetime
from typing import Any


def save_snapshot(
    conn: sqlite3.Connection,
    kind: str,
    trade_date: str,
    snapshot_at: str,
    payload: dict[str, Any],
    generated_at: str | None = None,
) -> None:
    blob = zlib.compress(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO today_snapshot "
            "(trade_date, snapshot_at, kind, payload, generated_at) VALUES (?, ?, ?, ?, ?)",
            (
                trade_date,
                snapshot_at,
                kind,
                blob,
                generated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
