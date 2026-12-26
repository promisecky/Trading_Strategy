"""每日排名因子明细：直接读 ranking_detail_daily；缺失时用 build_day 物化。"""

from __future__ import annotations

import json
import sqlite3
import zlib
from typing import Any


def _decode(blob: bytes) -> dict[str, Any]:
    return json.loads(zlib.decompress(blob).decode("utf-8"))


def get(conn: sqlite3.Connection, strategy: str, day: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT payload FROM ranking_detail_daily WHERE strategy=? AND signal_date=?",
        (strategy, day),
    ).fetchone()
    return _decode(row["payload"]) if row else None


def get_or_build(conn: sqlite3.Connection, strategy: str, day: str) -> dict[str, Any]:
    hit = get(conn, strategy, day)
    if hit is not None:
        return hit
    from pentad.finance.rankings import build

    build.build_day(conn, day)
    hit = get(conn, strategy, day)
    if hit is not None:
        return hit
    return {"strategy": strategy, "date": day, "scored": 0, "details": {}}
