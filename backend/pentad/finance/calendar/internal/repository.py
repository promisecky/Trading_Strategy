"""trade_calendar 交易日历表：数据访问层。

表名引用 `app.finance.data.calendar_schema` 的 T_* 字典；分区：增删改（替换）/ 查。
"""

from __future__ import annotations

from pentad.core.db import get_conn
from pentad.finance.data.calendar_schema import T_TRADE_CALENDAR

# ============================ 增删改（整体替换） ============================

def replace_all(dates: list[str]) -> int:
    with get_conn() as conn:
        conn.execute(f"DELETE FROM {T_TRADE_CALENDAR}")
        conn.executemany(f"INSERT INTO {T_TRADE_CALENDAR} (date) VALUES (?)", [(d,) for d in dates])
    return len(dates)


# ============================ 查（只读） ============================

def all_dates() -> list[str]:
    return [r["date"] for r in get_conn().execute(f"SELECT date FROM {T_TRADE_CALENDAR} ORDER BY date")]


def trading_days_between(start_date: str, end_date: str) -> list[str]:
    return [
        r["date"]
        for r in get_conn().execute(
            f"SELECT date FROM {T_TRADE_CALENDAR} WHERE date BETWEEN ? AND ? ORDER BY date",
            (start_date, end_date),
        )
    ]


def last_trading_day(on_or_before: str) -> str | None:
    row = get_conn().execute(
        f"SELECT MAX(date) AS d FROM {T_TRADE_CALENDAR} WHERE date <= ?", (on_or_before,)
    ).fetchone()
    return row["d"] if row else None
