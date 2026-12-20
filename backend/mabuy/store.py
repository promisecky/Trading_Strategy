"""破线买入策略存储层: mabuy_kline / mabuy_dividend / mabuy_meta。

表结构由本模块 init_tables() 自建(CREATE TABLE IF NOT EXISTS, 幂等), 不改动
base/store/database.py — 遵循"新策略独立隔离原则", 也避免与其他并行开发的
策略模块在迁移函数上产生冲突。

存储口径:
  close/open/high/low = 自建等比全收益(TR)价; raw_* = 数据源原始价(指数则相同);
  factor = TR/raw 复权因子(锚定首日=1), 前端展示用 qfq = TR / factor_last
  (等比前复权, 与主流软件默认口径一致, 且 MA 交叉信号与 TR 完全等价)。
"""

from __future__ import annotations

import sqlite3

from base.store.database import get_connection
from mabuy.config import SCHEMA_VERSION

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
            CREATE TABLE IF NOT EXISTS mabuy_kline (
                code            TEXT NOT NULL,
                date            TEXT NOT NULL,
                open            REAL,
                high            REAL,
                low             REAL,
                close           REAL,
                raw_open        REAL,
                raw_high        REAL,
                raw_low         REAL,
                raw_close       REAL,
                factor          REAL,
                volume          REAL,
                pe              REAL,
                dps             REAL,
                ohlc_synthetic  INTEGER DEFAULT 0,
                source          TEXT,
                updated_at      TEXT DEFAULT (datetime('now','localtime')),
                PRIMARY KEY (code, date)
            );

            CREATE INDEX IF NOT EXISTS idx_mabuy_kline_code ON mabuy_kline(code, date);

            CREATE TABLE IF NOT EXISTS mabuy_dividend (
                code        TEXT NOT NULL,
                ex_date     TEXT NOT NULL,
                dps         REAL NOT NULL,
                dps_tx      REAL,
                src         TEXT,
                PRIMARY KEY (code, ex_date)
            );

            CREATE TABLE IF NOT EXISTS mabuy_meta (
                key        TEXT PRIMARY KEY,
                value      TEXT,
                updated_at TEXT DEFAULT (datetime('now','localtime'))
            );
            """
        )
        conn.commit()
        conn.execute(
            "INSERT INTO mabuy_meta(key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()
    _init_done = True


def upsert_kline(code: str, rows: list[dict], source: str) -> int:
    """批量写入(存在则更新); rows 需含 date/open/high/low/close/raw_*/factor/volume/pe/dps。"""
    if not rows:
        return 0
    init_tables()
    conn = get_connection()
    try:
        conn.executemany(
            """
            INSERT INTO mabuy_kline
                (code, date, open, high, low, close, raw_open, raw_high, raw_low, raw_close,
                 factor, volume, pe, dps, ohlc_synthetic, source, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))
            ON CONFLICT(code, date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
                raw_open=excluded.raw_open, raw_high=excluded.raw_high,
                raw_low=excluded.raw_low, raw_close=excluded.raw_close,
                factor=excluded.factor, volume=excluded.volume, pe=excluded.pe,
                dps=excluded.dps, ohlc_synthetic=excluded.ohlc_synthetic,
                source=excluded.source, updated_at=datetime('now','localtime')
            """,
            [
                (
                    code,
                    r["date"],
                    r.get("open"),
                    r.get("high"),
                    r.get("low"),
                    r.get("close"),
                    r.get("raw_open", r.get("open")),
                    r.get("raw_high", r.get("high")),
                    r.get("raw_low", r.get("low")),
                    r.get("raw_close", r.get("close")),
                    r.get("factor", 1.0),
                    r.get("volume"),
                    r.get("pe"),
                    r.get("dps"),
                    1 if r.get("ohlc_synthetic") else 0,
                    source,
                )
                for r in rows
            ],
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def upsert_dividends(code: str, divs: list[dict]) -> int:
    if not divs:
        return 0
    init_tables()
    conn = get_connection()
    try:
        conn.executemany(
            "INSERT INTO mabuy_dividend(code, ex_date, dps, dps_tx, src) VALUES (?,?,?,?,?) "
            "ON CONFLICT(code, ex_date) DO UPDATE SET dps=excluded.dps, dps_tx=excluded.dps_tx, src=excluded.src",
            [(code, d["date"], d["dps"], d.get("dps_tencent"), d.get("src")) for d in divs],
        )
        conn.commit()
        return len(divs)
    finally:
        conn.close()


def get_bars(code: str, start: str | None = None, end: str | None = None) -> list[dict]:
    """按日期升序返回规范序列(TR 口径 + 原始价 + PE + dps)。"""
    init_tables()
    sql = (
        "SELECT date, open, high, low, close, raw_open, raw_high, raw_low, raw_close, "
        "factor, volume, pe, dps, ohlc_synthetic FROM mabuy_kline WHERE code=?"
    )
    params: list = [code]
    if start:
        sql += " AND date>=?"
        params.append(start)
    if end:
        sql += " AND date<=?"
        params.append(end)
    sql += " ORDER BY date ASC"
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def summary(code: str) -> dict | None:
    """单标的概览(纯 SQL 聚合, 不拉全量K线): 行数/首末日与价/MA250起算日/分红汇总。"""
    init_tables()
    conn = get_connection()
    try:
        r = conn.execute(
            "SELECT COUNT(*) AS n, MIN(date) AS lo, MAX(date) AS hi, MAX(updated_at) AS up "
            "FROM mabuy_kline WHERE code=?",
            (code,),
        ).fetchone()
        if not r or not r["n"]:
            return None
        first = conn.execute(
            "SELECT date, close, raw_close FROM mabuy_kline WHERE code=? ORDER BY date ASC LIMIT 1", (code,)
        ).fetchone()
        last = conn.execute(
            "SELECT date, close, raw_close FROM mabuy_kline WHERE code=? ORDER BY date DESC LIMIT 1", (code,)
        ).fetchone()
        ma250 = conn.execute(
            "SELECT date FROM mabuy_kline WHERE code=? ORDER BY date ASC LIMIT 1 OFFSET 249", (code,)
        ).fetchone()
        d = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(dps), 0) AS s FROM mabuy_dividend WHERE code=?", (code,)
        ).fetchone()
        return {
            "rows": r["n"],
            "first": r["lo"],
            "last": r["hi"],
            "updated": r["up"],
            "first_close": first["close"],
            "last_close": last["close"],
            "first_raw": first["raw_close"],
            "last_raw": last["raw_close"],
            "ma250_from": ma250["date"] if ma250 else None,
            "dividends": d["n"],
            "dps_total": round(d["s"], 4),
        }
    finally:
        conn.close()


def get_dividends(code: str) -> list[dict]:
    init_tables()
    conn = get_connection()
    try:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT ex_date, dps, dps_tx, src FROM mabuy_dividend WHERE code=? ORDER BY ex_date", (code,)
            ).fetchall()
        ]
    finally:
        conn.close()


def codes_with_rows() -> dict[str, dict]:
    """{code: {rows, first, last, updated}} — 数据状态总览。"""
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT code, COUNT(*) AS n, MIN(date) AS lo, MAX(date) AS hi, MAX(updated_at) AS up "
            "FROM mabuy_kline GROUP BY code"
        ).fetchall()
        return {r["code"]: {"rows": r["n"], "first": r["lo"], "last": r["hi"], "updated": r["up"]} for r in rows}
    finally:
        conn.close()


def last_date(code: str) -> str | None:
    init_tables()
    conn = get_connection()
    try:
        r = conn.execute("SELECT MAX(date) AS d FROM mabuy_kline WHERE code=?", (code,)).fetchone()
        return r["d"] if r else None
    finally:
        conn.close()


def set_meta(key: str, value: str) -> None:
    init_tables()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO mabuy_meta(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def get_meta(key: str) -> str | None:
    conn = get_connection()
    try:
        r = conn.execute("SELECT value FROM mabuy_meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None
    except sqlite3.OperationalError:
        return None  # 表尚未创建
    finally:
        conn.close()
