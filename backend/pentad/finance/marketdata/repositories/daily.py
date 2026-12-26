"""etf_daily 日K表写入与覆盖查询。"""

from __future__ import annotations

from typing import Any

from pentad.core.db import get_conn

_FIELDS = ("open", "close", "high", "low", "volume", "raw_close")


def _same_value(left: Any, right: Any) -> bool:
    if left is None and right is None:
        return True
    if left is None or right is None:
        return False
    try:
        return abs(float(left) - float(right)) <= 1e-9
    except (TypeError, ValueError):
        return left == right


def _log_historical_daily_change(conn, *, code: str, repair_from: str, detail: str) -> None:
    from pentad.finance.marketdata.changes import record_change

    try:
        with conn:
            record_change(
                conn,
                source="raw_data",
                repair_from=repair_from,
                code=code,
                change_date=repair_from,
                detail=detail,
            )
            conn.commit()
    except Exception:  # noqa: BLE001 - 变更日志失败不能阻断主行情写入
        pass

_UPSERT_SQL = """
INSERT INTO etf_daily (date, code, open, close, high, low, volume, raw_close)
VALUES (:date, :code, :open, :close, :high, :low, :volume, :raw_close)
ON CONFLICT(date, code) DO UPDATE SET
    open=COALESCE(excluded.open, open),
    close=COALESCE(excluded.close, close),
    high=COALESCE(excluded.high, high),
    low=COALESCE(excluded.low, low),
    volume=COALESCE(excluded.volume, volume),
    raw_close=COALESCE(excluded.raw_close, raw_close)
"""


def upsert_rows(code: str, rows: list[dict]) -> int:
    """写入某日K序列(边拉边写场景逐批调用); 返回写入条数。

    如果补丁改动了早于全局最新日期的历史行（或补录了历史日期），写入
    `etf_data_change`，由应用层触发宏观/排名/全天候重算；当日终值更新不算历史变化。
    """
    if not rows:
        return 0
    conn = get_conn()
    payload = [
        {
            "date": r["date"],
            "code": code,
            "open": r.get("open"),
            "close": r.get("close"),
            "high": r.get("high"),
            "low": r.get("low"),
            "volume": r.get("volume"),
            "raw_close": r.get("raw_close"),
        }
        for r in rows
    ]
    date_set = {str(r["date"])[:10] for r in payload}
    max_before_row = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
    max_before = str(max_before_row[0])[:10] if max_before_row and max_before_row[0] else None
    historical_dates: list[str] = []
    if max_before:
        old_rows = {
            str(r["date"])[:10]: r
            for r in conn.execute(
                "SELECT date, open, close, high, low, volume, raw_close FROM etf_daily "
                "WHERE code=? AND date BETWEEN ? AND ?",
                (code, min(date_set), max(date_set)),
            )
            if str(r["date"])[:10] in date_set
        }
        for row in payload:
            day = str(row["date"])[:10]
            if day >= max_before:
                continue
            old = old_rows.get(day)
            if old is None:
                historical_dates.append(day)
                continue
            if any(not _same_value(old[field], row.get(field)) for field in _FIELDS):
                historical_dates.append(day)
    with conn:
        conn.executemany(_UPSERT_SQL, payload)
    if historical_dates:
        _log_historical_daily_change(
            conn,
            code=code,
            repair_from=min(historical_dates),
            detail=(
                f"日线历史修订 {len(historical_dates)} 天 "
                f"({min(historical_dates)} ~ {max(historical_dates)})"
            ),
        )
    return len(rows)


def coverage(code: str) -> dict[str, Any]:
    row = (
        get_conn()
        .execute(
            "SELECT MIN(date) AS first_date, MAX(date) AS last_date, COUNT(*) AS n FROM etf_daily WHERE code=?",
            (code,),
        )
        .fetchone()
    )
    return {"first_date": row["first_date"], "last_date": row["last_date"], "rows": row["n"]}


def history(code: str, limit: int = 800) -> list[dict]:
    """按日期升序返回最近 limit 根(默认 800, 覆盖腾讯单次区间上限)。"""
    rows = (
        get_conn()
        .execute(
            "SELECT date, open, close, high, low, volume, raw_close FROM etf_daily "
            "WHERE code=? ORDER BY date DESC LIMIT ?",
            (code, limit),
        )
        .fetchall()
    )
    return [dict(r) for r in reversed(rows)]


def history_until(code: str, end: str, limit: int = 120) -> list[dict]:
    """截止 end 的最近 limit 根(时点回放用, 绝不返回 end 之后的行)。"""
    rows = (
        get_conn()
        .execute(
            "SELECT date, open, close, high, low, volume, raw_close FROM etf_daily "
            "WHERE code=? AND date<=? ORDER BY date DESC LIMIT ?",
            (code, end, limit),
        )
        .fetchall()
    )
    return [dict(r) for r in reversed(rows)]


def window(code: str, start: str, end: str) -> list[dict]:
    """指定日期区间的已存 K 线，供复权重叠审计对比。"""
    return [
        dict(r)
        for r in get_conn().execute(
            "SELECT date, open, close, high, low, volume, raw_close FROM etf_daily "
            "WHERE code=? AND date BETWEEN ? AND ? ORDER BY date",
            (code, start, end),
        )
    ]


def latest_per_code() -> dict[str, str]:
    """全部标的的最新 K 线日期 {code: date}, 回填增量判断用。"""
    return {
        r["code"]: r["last_date"]
        for r in get_conn().execute("SELECT code, MAX(date) AS last_date FROM etf_daily GROUP BY code")
        if r["last_date"]
    }


def stats_per_code() -> dict[str, tuple[str, str, int]]:
    """{code: (最早日期, 最新日期, 行数)}; 最早日期用于识别被旧回填下限截断的标的。"""
    return {
        r["code"]: (r["first_date"], r["last_date"], r["n"])
        for r in get_conn().execute(
            "SELECT code, MIN(date) AS first_date, MAX(date) AS last_date, COUNT(*) AS n FROM etf_daily GROUP BY code"
        )
    }


def update_raw_closes(code: str, values: dict[str, float]) -> int:
    """把未复权收盘按日期写回；只补缺失/更新 raw_close，不动 qfq 列。"""
    if not values:
        return 0
    conn = get_conn()
    max_before_row = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
    max_before = str(max_before_row[0])[:10] if max_before_row and max_before_row[0] else None
    dates = sorted(str(day)[:10] for day in values)
    old = {
        str(r["date"])[:10]: r["raw_close"]
        for r in conn.execute(
            "SELECT date, raw_close FROM etf_daily WHERE code=? AND date BETWEEN ? AND ?",
            (code, dates[0], dates[-1]),
        )
    }
    changed = [
        day
        for day, close in values.items()
        if not _same_value(old.get(str(day)[:10]), close)
        and (max_before is None or str(day)[:10] < max_before)
    ]
    with conn:
        conn.executemany(
            "UPDATE etf_daily SET raw_close=? WHERE code=? AND date=?",
            [(float(close), code, day) for day, close in values.items()],
        )
    if changed:
        _log_historical_daily_change(
            conn,
            code=code,
            repair_from=min(changed),
            detail=f"raw_close 历史修订 {len(changed)} 天",
        )
    return len(values)

