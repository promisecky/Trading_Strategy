"""四标的策略存储层: quad_kline / quad_event / quad_valuation / quad_audit / quad_meta。

表结构由本模块 init_tables() 自建(CREATE TABLE IF NOT EXISTS, 幂等), 不改动
base/store/database.py —— 遵循"新策略独立隔离原则", 避免与并行开发的模块冲突。

存储口径:
  open/high/low/close = 自建等比全收益(TR)价; raw_* = 数据源原始成交价;
  factor = TR/raw 事件因子(首日=1, 只在分红/份额折算日跳变);
  展示用 qfq = TR / factor_last(等比前复权, 与主流软件同口径)。
  quad_valuation.pb = 指数月频市净率(全历史), pct 在引擎内按点位时点展开。
"""

from __future__ import annotations

import sqlite3

from base.store.database import get_connection
from quad.config import SCHEMA_VERSION

_init_done = False


def init_tables() -> None:
    """幂等建表 + 索引; 进程内只执行一次。"""
    global _init_done
    if _init_done:
        return
    conn = get_connection()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS quad_kline (
                code        TEXT NOT NULL,
                date        TEXT NOT NULL,
                open        REAL, high REAL, low REAL, close REAL,
                raw_open    REAL, raw_high REAL, raw_low REAL, raw_close REAL,
                factor      REAL,
                volume      REAL,
                source      TEXT,
                updated_at  TEXT DEFAULT (datetime('now','localtime')),
                PRIMARY KEY (code, date)
            );
            CREATE INDEX IF NOT EXISTS idx_quad_kline_code ON quad_kline(code, date);

            CREATE TABLE IF NOT EXISTS quad_event (
                code      TEXT NOT NULL,
                date      TEXT NOT NULL,
                factor    REAL NOT NULL,
                kind      TEXT,
                note      TEXT,
                PRIMARY KEY (code, date)
            );

            CREATE TABLE IF NOT EXISTS quad_valuation (
                code    TEXT NOT NULL,
                date    TEXT NOT NULL,
                pb      REAL,
                idx     REAL,
                PRIMARY KEY (code, date)
            );

            CREATE TABLE IF NOT EXISTS quad_audit (
                code       TEXT NOT NULL,
                key        TEXT NOT NULL,
                value      TEXT,
                updated_at TEXT DEFAULT (datetime('now','localtime')),
                PRIMARY KEY (code, key)
            );

            CREATE TABLE IF NOT EXISTS quad_meta (
                key        TEXT PRIMARY KEY,
                value      TEXT,
                updated_at TEXT DEFAULT (datetime('now','localtime'))
            );
            """
        )
        conn.execute(
            "INSERT INTO quad_meta(key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()
    _init_done = True


def upsert_kline(code: str, rows: list[dict], source: str) -> int:
    """批量写入(存在则更新); rows 需含 date/open/high/low/close/raw_*/factor/volume。"""
    if not rows:
        return 0
    init_tables()
    conn = get_connection()
    try:
        conn.executemany(
            """
            INSERT INTO quad_kline
                (code, date, open, high, low, close, raw_open, raw_high, raw_low, raw_close,
                 factor, volume, source, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))
            ON CONFLICT(code, date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
                raw_open=excluded.raw_open, raw_high=excluded.raw_high,
                raw_low=excluded.raw_low, raw_close=excluded.raw_close,
                factor=excluded.factor, volume=excluded.volume, source=excluded.source,
                updated_at=datetime('now','localtime')
            """,
            [
                (
                    code,
                    r["date"],
                    r["open"],
                    r["high"],
                    r["low"],
                    r["close"],
                    r["raw_open"],
                    r["raw_high"],
                    r["raw_low"],
                    r["raw_close"],
                    r["factor"],
                    r.get("volume"),
                    source,
                )
                for r in rows
            ],
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def upsert_events(code: str, events: list[dict]) -> int:
    if not events:
        return 0
    init_tables()
    conn = get_connection()
    try:
        conn.executemany(
            "INSERT INTO quad_event(code, date, factor, kind, note) VALUES (?,?,?,?,?) "
            "ON CONFLICT(code, date) DO UPDATE SET factor=excluded.factor, "
            "kind=excluded.kind, note=excluded.note",
            [(code, e["date"], e["factor"], e.get("kind"), e.get("note")) for e in events],
        )
        conn.commit()
        return len(events)
    finally:
        conn.close()


def upsert_valuation(code: str, rows: list[tuple[str, float | None, float | None]]) -> int:
    """rows=[(date, pb, index_close)]; 空值不覆盖旧值(COALESCE)。"""
    if not rows:
        return 0
    init_tables()
    conn = get_connection()
    try:
        conn.executemany(
            "INSERT INTO quad_valuation(code, date, pb, idx) VALUES (?,?,?,?) "
            "ON CONFLICT(code, date) DO UPDATE SET pb=COALESCE(excluded.pb, pb), idx=COALESCE(excluded.idx, idx)",
            [(code, d, pb, idx) for d, pb, idx in rows],
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def get_bars(code: str) -> list[dict]:
    """按日期升序返回规范序列(TR 口径 + 原始价)。"""
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT date, open, high, low, close, raw_open, raw_high, raw_low, raw_close, factor, volume "
            "FROM quad_kline WHERE code=? ORDER BY date ASC",
            (code,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_events(code: str) -> list[dict]:
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT date, factor, kind, note FROM quad_event WHERE code=? ORDER BY date", (code,)
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_valuation(code: str) -> list[dict]:
    """月频 PB 序列(date/pb/idx), 按日期升序。code 为指数代码(000300/000905)。"""
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT date, pb, idx FROM quad_valuation WHERE code=? AND pb IS NOT NULL ORDER BY date", (code,)
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def summary(code: str) -> dict | None:
    """单标的概览(纯 SQL 聚合, 不拉全量K线)。"""
    init_tables()
    conn = get_connection()
    try:
        r = conn.execute(
            "SELECT COUNT(*) AS n, MIN(date) AS lo, MAX(date) AS hi, MAX(updated_at) AS up "
            "FROM quad_kline WHERE code=?",
            (code,),
        ).fetchone()
        if not r or not r["n"]:
            return None
        first = conn.execute(
            "SELECT date, close, raw_close FROM quad_kline WHERE code=? ORDER BY date ASC LIMIT 1", (code,)
        ).fetchone()
        last = conn.execute(
            "SELECT date, close, raw_close, factor FROM quad_kline WHERE code=? ORDER BY date DESC LIMIT 1", (code,)
        ).fetchone()
        ev = conn.execute("SELECT COUNT(*) AS n FROM quad_event WHERE code=?", (code,)).fetchone()
        return {
            "rows": r["n"],
            "first": r["lo"],
            "last": r["hi"],
            "updated": r["up"],
            "first_close": first["close"],
            "last_close": last["close"],
            "first_raw": first["raw_close"],
            "last_raw": last["raw_close"],
            "factor": last["factor"],
            "events": ev["n"] if ev else 0,
        }
    finally:
        conn.close()


def codes_with_rows() -> dict[str, dict]:
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT code, COUNT(*) AS n, MIN(date) AS lo, MAX(date) AS hi, MAX(updated_at) AS up "
            "FROM quad_kline GROUP BY code"
        ).fetchall()
        return {r["code"]: {"rows": r["n"], "first": r["lo"], "last": r["hi"], "updated": r["up"]} for r in rows}
    finally:
        conn.close()


def last_date(code: str) -> str | None:
    init_tables()
    conn = get_connection()
    try:
        r = conn.execute("SELECT MAX(date) AS d FROM quad_kline WHERE code=?", (code,)).fetchone()
        return r["d"] if r else None
    finally:
        conn.close()


def set_audit(code: str, key: str, value: str) -> None:
    init_tables()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO quad_audit(code, key, value) VALUES (?,?,?) "
            "ON CONFLICT(code, key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')",
            (code, key, value),
        )
        conn.commit()
    finally:
        conn.close()


def get_audit(code: str) -> dict[str, str]:
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute("SELECT key, value FROM quad_audit WHERE code=?", (code,)).fetchall()
        return {r["key"]: r["value"] for r in rows}
    finally:
        conn.close()


def set_meta(key: str, value: str) -> None:
    init_tables()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO quad_meta(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def get_meta(key: str) -> str | None:
    conn = get_connection()
    try:
        r = conn.execute("SELECT value FROM quad_meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None
    except sqlite3.OperationalError:
        return None  # 表尚未创建
    finally:
        conn.close()
