"""V10 只读复用交易日、两市成交额、合计融资和未复权份额。缺库时使用独立行情源。"""

from __future__ import annotations

import sqlite3
from contextlib import closing

from base.config import DB_PATH


def local_inputs(start_date: str, end_date: str) -> dict:
    if not DB_PATH.is_file():
        return {}
    try:
        with closing(sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            span = (start_date, end_date)
            days = [
                r[0] for r in conn.execute("SELECT date FROM trade_calendar WHERE date>=? ORDER BY date", (start_date,))
            ]
            tv = dict(conn.execute("SELECT date,total_amount_yi FROM market_turnover WHERE date BETWEEN ? AND ?", span))
            mar = dict(
                conn.execute(
                    "SELECT date,fin_balance_yi FROM margin_trading WHERE date BETWEEN ? AND ? AND source='combined'",
                    span,
                )
            )
            shares: dict = {}
            for d, c, v in conn.execute(
                "SELECT date,code,shares_yi FROM etf_daily WHERE date BETWEEN ? AND ? AND shares_yi>0", span
            ):
                shares.setdefault(d, {})[c] = v
            return {"days": days, "turnover": tv, "margin": mar, "shares": shares}
    except sqlite3.Error:
        return {}
