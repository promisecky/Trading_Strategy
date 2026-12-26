"""全天候引擎的日度事实表：建表、单日写入、断点读取与区间清理。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from pentad.core.revision import bump

from .history_schema import _STATE_HISTORY_COLUMNS, HISTORY_REVISION_KEY


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def history_revision(conn: sqlite3.Connection) -> str | None:
    """读取全天候历史结果版本；历史行被重写后递增，正常追加新交易日不变。"""
    try:
        row = conn.execute("SELECT value FROM app_meta WHERE key=?", (HISTORY_REVISION_KEY,)).fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row and row[0] is not None else None


def _bump_history_revision(conn: sqlite3.Connection) -> str | None:
    try:
        return bump(conn, HISTORY_REVISION_KEY)
    except sqlite3.OperationalError as exc:
        if "no such table: app_meta" not in str(exc):
            raise
        return None


def _historical_change(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    state_rows: list[dict[str, Any]],
) -> bool:
    """判断本次写入是否改写了“已有最新日之前”的历史状态行。

    最新交易日内的修订由记录页增量窗口刷新覆盖，不触发全量缓存失效；
    只有历史日期被改写、删除或在历史区间补入新行时才需要递增历史版本。
    """
    latest_row = conn.execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    if latest is None:
        return False
    start_day, end_day = str(start)[:10], min(str(end)[:10], latest)
    if start_day > end_day:
        return False
    old_rows = conn.execute(
        f"SELECT {', '.join(_STATE_HISTORY_COLUMNS)} FROM allweather_state_daily "
        "WHERE date BETWEEN ? AND ? AND date < ? ORDER BY date",
        (start_day, end_day, latest),
    ).fetchall()
    new_rows = [
        row for row in state_rows if start_day <= str(row["date"])[:10] <= end_day and str(row["date"])[:10] < latest
    ]
    if not old_rows and not new_rows:
        return False
    if len(old_rows) != len(new_rows):
        return True
    old_by_date = {str(row[0])[:10]: tuple(row) for row in old_rows}
    for row in new_rows:
        date = str(row["date"])[:10]
        old = old_by_date.get(date)
        if old is None:
            return True
        if tuple(row[column] for column in _STATE_HISTORY_COLUMNS) != old:
            return True
    return False
