"""trade_calendar 交易日历表。"""

from __future__ import annotations

from pentad.core.db import get_conn


def replace_all(dates: list[str]) -> int:
    with get_conn() as conn:
        conn.execute("DELETE FROM trade_calendar")
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(d,) for d in dates])
    return len(dates)


def all_dates() -> list[str]:
    return [r["date"] for r in get_conn().execute("SELECT date FROM trade_calendar ORDER BY date")]


def trading_days_between(start_date: str, end_date: str) -> list[str]:
    return [
        r["date"]
        for r in get_conn().execute(
            "SELECT date FROM trade_calendar WHERE date BETWEEN ? AND ? ORDER BY date", (start_date, end_date)
        )
    ]


def last_trading_day(on_or_before: str) -> str | None:
    row = get_conn().execute("SELECT MAX(date) AS d FROM trade_calendar WHERE date <= ?", (on_or_before,)).fetchone()
    return row["d"] if row else None
