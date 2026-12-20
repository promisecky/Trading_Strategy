"""离线观测工具只读预检。交易日历未覆盖或日度份额已经齐全时不拉取。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


def needs_observation(database: Path, day: str, codes: tuple[str, ...]) -> bool:
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM trade_calendar WHERE date=?", (day,)).fetchone():
            raise ValueError("缺少交易日历或非交易日")
        complete = db.execute("SELECT code FROM etf_daily WHERE date=? AND shares_yi > 0", (day,))
        return not set(codes).issubset({r[0] for r in complete})
