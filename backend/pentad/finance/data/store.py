"""L2 宏观事实表：日度状态、广度明细、盘中采样。"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS fact_macro_daily (
    signal_date TEXT PRIMARY KEY,
    hs300_close REAL,
    hs300_ma250 REAL,
    hs300_below_ma250 INTEGER NOT NULL,
    breadth60 REAL,
    breadth_threshold REAL NOT NULL,
    risk_condition INTEGER NOT NULL,
    ret1_valid INTEGER,
    ret1_up INTEGER,
    ret1_down INTEGER,
    ret1_flat INTEGER,
    ret1_up_ratio REAL,
    ret1_down_ratio REAL,
    ret1_flat_ratio REAL,
    median_ret1 REAL,
    up_ratio_ma10 REAL,
    hs300_vol20 REAL,
    theme_share_growth20 REAL,
    generated_at TEXT
);
CREATE TABLE IF NOT EXISTS fact_macro_breadth (
    signal_date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    theme TEXT,
    group_name TEXT,
    close REAL,
    ma60 REAL,
    ma59 REAL,
    deviation REAL,
    above INTEGER NOT NULL,
    ret1 REAL,
    ret5 REAL,
    ret20 REAL,
    amount_yi REAL,
    aum_yi REAL,
    PRIMARY KEY (signal_date, code)
);
CREATE INDEX IF NOT EXISTS idx_fact_macro_breadth_date ON fact_macro_breadth (signal_date, above);
-- 客观份额拆分日度事实：仅由 etf_share_scale(method='split', ratio>1) 聚合，不含分类/策略判断。
-- trade_date 为拆分发生交易日（份额表日期）；20d 列是截至该交易日滚动 20 个交易日的口径。
CREATE TABLE IF NOT EXISTS fact_macro_split_daily (
    trade_date TEXT PRIMARY KEY,
    split_event_count INTEGER NOT NULL DEFAULT 0,
    split_etf_count INTEGER NOT NULL DEFAULT 0,
    split_ratio_sum REAL NOT NULL DEFAULT 0,
    split_ratio_max REAL,
    split_event_count_20d INTEGER NOT NULL DEFAULT 0,
    split_etf_count_20d INTEGER NOT NULL DEFAULT 0,
    split_ratio_sum_20d REAL NOT NULL DEFAULT 0,
    split_ratio_max_20d REAL,
    generated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fact_macro_split_event (
    trade_date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    ratio REAL NOT NULL,
    detected_at TEXT,
    PRIMARY KEY (trade_date, code)
);
CREATE INDEX IF NOT EXISTS idx_fact_macro_split_event_date
    ON fact_macro_split_event (trade_date);
CREATE TABLE IF NOT EXISTS fact_macro_intraday (
    trade_date TEXT NOT NULL,
    ts TEXT NOT NULL,
    above INTEGER NOT NULL,
    below INTEGER NOT NULL,
    valid INTEGER NOT NULL,
    breadth60 REAL,
    up INTEGER,
    down INTEGER,
    flat INTEGER,
    median_pct REAL,
    hs300_price REAL,
    hs300_pct REAL,
    up_ratio_ma10 REAL,
    hs300_vol20 REAL,
    theme_share_growth20 REAL,
    PRIMARY KEY (trade_date, ts)
);
"""


_MACRO_DAILY_MIGRATIONS = {
    "ret1_valid": "INTEGER",
    "ret1_up": "INTEGER",
    "ret1_down": "INTEGER",
    "ret1_flat": "INTEGER",
    "ret1_up_ratio": "REAL",
    "ret1_down_ratio": "REAL",
    "ret1_flat_ratio": "REAL",
    "median_ret1": "REAL",
    "up_ratio_ma10": "REAL",
    "hs300_vol20": "REAL",
    "theme_share_growth20": "REAL",
}

_MACRO_INTRADAY_MIGRATIONS = {
    "up_ratio_ma10": "REAL",
    "hs300_vol20": "REAL",
    "theme_share_growth20": "REAL",
}


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    with conn:
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _ensure_columns(conn, "fact_macro_daily", _MACRO_DAILY_MIGRATIONS)
    _ensure_columns(conn, "fact_macro_intraday", _MACRO_INTRADAY_MIGRATIONS)
    # 旧过渡版本曾把策略乘数写进宏观事实；严格事实/策略分离后移除该列。
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(fact_macro_daily)")}
    if "theme_risk_multiplier" in columns:
        try:
            with conn:
                conn.execute("ALTER TABLE fact_macro_daily DROP COLUMN theme_risk_multiplier")
        except sqlite3.OperationalError:
            pass


def replace_macro(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with conn:
        conn.executemany(
            """INSERT OR REPLACE INTO fact_macro_daily
            (signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60,
             breadth_threshold, risk_condition, ret1_valid, ret1_up, ret1_down, ret1_flat,
             ret1_up_ratio, ret1_down_ratio, ret1_flat_ratio, median_ret1,
             up_ratio_ma10, hs300_vol20, theme_share_growth20, generated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    r["signal_date"],
                    r.get("hs300_close"),
                    r.get("hs300_ma250"),
                    1 if r.get("hs300_below_ma250") else 0,
                    r.get("breadth60"),
                    r.get("breadth_threshold", 0.30),
                    1 if r.get("risk_condition") else 0,
                    r.get("ret1_valid"),
                    r.get("ret1_up"),
                    r.get("ret1_down"),
                    r.get("ret1_flat"),
                    r.get("ret1_up_ratio"),
                    r.get("ret1_down_ratio"),
                    r.get("ret1_flat_ratio"),
                    r.get("median_ret1"),
                    r.get("up_ratio_ma10"),
                    r.get("hs300_vol20"),
                    r.get("theme_share_growth20"),
                    r.get("generated_at") or now,
                )
                for r in rows
            ],
        )
    return len(rows)


def get_macro(conn: sqlite3.Connection, signal_date: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM fact_macro_daily WHERE signal_date = ?", (signal_date,)).fetchone()
    return dict(row) if row else None


def replace_macro_breadth(conn: sqlite3.Connection, signal_date: str, rows: list[dict[str, Any]]) -> int:
    with conn:
        conn.execute("DELETE FROM fact_macro_breadth WHERE signal_date = ?", (signal_date,))
        conn.executemany(
            """INSERT OR REPLACE INTO fact_macro_breadth
            (signal_date, code, name, theme, group_name, close, ma60, ma59, deviation,
             above, ret1, ret5, ret20, amount_yi, aum_yi)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    signal_date,
                    r["code"],
                    r.get("name"),
                    r.get("theme"),
                    r.get("group"),
                    r.get("close"),
                    r.get("ma60"),
                    r.get("ma59"),
                    r.get("deviation"),
                    1 if r.get("above") else 0,
                    r.get("ret1"),
                    r.get("ret5"),
                    r.get("ret20"),
                    r.get("amount_yi"),
                    r.get("aum_yi"),
                )
                for r in rows
            ],
        )
    return len(rows)


def replace_macro_split_facts(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    daily_rows: list[dict[str, Any]],
    event_rows: list[dict[str, Any]],
) -> dict[str, int]:
    """按区间整体替换客观份额拆分事实（日度汇总 + 明细事件），单事务写入。"""
    start_day, end_day = str(start)[:10], str(end)[:10]
    with conn:
        conn.execute(
            "DELETE FROM fact_macro_split_daily WHERE trade_date BETWEEN ? AND ?",
            (start_day, end_day),
        )
        conn.execute(
            "DELETE FROM fact_macro_split_event WHERE trade_date BETWEEN ? AND ?",
            (start_day, end_day),
        )
        if daily_rows:
            conn.executemany(
                """INSERT INTO fact_macro_split_daily
                (trade_date, split_event_count, split_etf_count, split_ratio_sum, split_ratio_max,
                 split_event_count_20d, split_etf_count_20d, split_ratio_sum_20d,
                 split_ratio_max_20d, generated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        r["trade_date"],
                        int(r.get("split_event_count") or 0),
                        int(r.get("split_etf_count") or 0),
                        float(r.get("split_ratio_sum") or 0.0),
                        r.get("split_ratio_max"),
                        int(r.get("split_event_count_20d") or 0),
                        int(r.get("split_etf_count_20d") or 0),
                        float(r.get("split_ratio_sum_20d") or 0.0),
                        r.get("split_ratio_max_20d"),
                        r.get("generated_at"),
                    )
                    for r in daily_rows
                ],
            )
        if event_rows:
            conn.executemany(
                """INSERT INTO fact_macro_split_event
                (trade_date, code, name, ratio, detected_at) VALUES (?, ?, ?, ?, ?)""",
                [
                    (
                        r["trade_date"],
                        r["code"],
                        r.get("name"),
                        float(r["ratio"]),
                        r.get("detected_at"),
                    )
                    for r in event_rows
                ],
            )
    return {"rows": len(daily_rows), "events": len(event_rows)}


def get_macro_split_fact(
    conn: sqlite3.Connection, trade_date: str
) -> dict[str, Any] | None:
    """按交易日读取单日拆分事实；缺表/无行返回 None。"""
    try:
        row = conn.execute(
            "SELECT * FROM fact_macro_split_daily WHERE trade_date = ?",
            (str(trade_date)[:10],),
        ).fetchone()
    except sqlite3.Error:
        return None
    return dict(row) if row else None


def latest_macro_split_fact_before(
    conn: sqlite3.Connection, signal_date: str
) -> dict[str, Any] | None:
    """读取严格早于 signal_date 的最近一条拆分事实（T-1 可用口径）。"""
    try:
        row = conn.execute(
            "SELECT * FROM fact_macro_split_daily WHERE trade_date < ? "
            "ORDER BY trade_date DESC LIMIT 1",
            (str(signal_date)[:10],),
        ).fetchone()
    except sqlite3.Error:
        return None
    return dict(row) if row else None


def list_macro_split_facts(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    """按时间升序读取拆分日度事实（供 API/研究只读）。"""
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("trade_date >= ?")
        params.append(str(start)[:10])
    if end:
        clauses.append("trade_date <= ?")
        params.append(str(end)[:10])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    try:
        rows = conn.execute(
            f"SELECT * FROM fact_macro_split_daily {where} ORDER BY trade_date", params
        ).fetchall()
    except sqlite3.Error:
        return []
    return [dict(row) for row in rows]


def list_macro_split_events(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    """读取拆分明细事件，可按日期升序返回。"""
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("trade_date >= ?")
        params.append(str(start)[:10])
    if end:
        clauses.append("trade_date <= ?")
        params.append(str(end)[:10])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    try:
        rows = conn.execute(
            f"SELECT trade_date, code, name, ratio, detected_at "
            f"FROM fact_macro_split_event {where} ORDER BY trade_date, code",
            params,
        ).fetchall()
    except sqlite3.Error:
        return []
    return [dict(row) for row in rows]


def list_macro_breadth(conn: sqlite3.Connection, signal_date: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM fact_macro_breadth WHERE signal_date = ? ORDER BY deviation DESC, code",
        (signal_date,),
    )
    return [dict(r) for r in rows]


def insert_macro_intraday(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    with conn:
        conn.execute(
            """INSERT OR REPLACE INTO fact_macro_intraday
            (trade_date, ts, above, below, valid, breadth60, up, down, flat, median_pct,
             hs300_price, hs300_pct, up_ratio_ma10, hs300_vol20, theme_share_growth20)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                row["trade_date"],
                row["ts"],
                int(row["above"]),
                int(row["below"]),
                int(row["valid"]),
                row.get("breadth60"),
                row.get("up"),
                row.get("down"),
                row.get("flat"),
                row.get("median_pct"),
                row.get("hs300_price"),
                row.get("hs300_pct"),
                row.get("up_ratio_ma10"),
                row.get("hs300_vol20"),
                row.get("theme_share_growth20"),
            ),
        )


def list_macro_intraday(conn: sqlite3.Connection, trade_date: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM fact_macro_intraday WHERE trade_date = ? ORDER BY ts", (trade_date,)
    )
    return [dict(r) for r in rows]
