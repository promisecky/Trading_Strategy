from __future__ import annotations

from base.store.database import get_connection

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
            CREATE TABLE IF NOT EXISTS grid_kline (
                code       TEXT NOT NULL,
                date       TEXT NOT NULL,
                open       REAL, high REAL, low REAL, close REAL,
                volume     REAL,
                prev_close REAL,
                adj_factor REAL,
                source     TEXT,
                updated_at TEXT DEFAULT (datetime('now','localtime')),
                PRIMARY KEY (code, date)
            );
            CREATE INDEX IF NOT EXISTS idx_grid_kline_code ON grid_kline(code, date);

            CREATE TABLE IF NOT EXISTS grid_meta (
                code       TEXT PRIMARY KEY,
                name       TEXT,
                kind       TEXT,          -- stock / etf
                tick       REAL,
                lot        INTEGER,
                source     TEXT,
                first_date TEXT,
                last_date  TEXT,
                rows       INTEGER,
                notes      TEXT,
                schema_ver INTEGER,
                fetched_at TEXT
            );

            CREATE TABLE IF NOT EXISTS grid_saved (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                title         TEXT,
                code          TEXT NOT NULL,
                name          TEXT,
                sel_start     TEXT NOT NULL,
                sel_end       TEXT NOT NULL,
                replay_start  TEXT NOT NULL,
                capital       REAL,
                commission_bp REAL,
                min_commission REAL,
                slippage_bp   REAL,
                stamp_tax_bp  REAL,
                stop_mode     TEXT,
                stop_pct      REAL,
                keep_lots     INTEGER,
                created_at    TEXT DEFAULT (datetime('now','localtime')),
                updated_at    TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS grid_symbol (
                code       TEXT PRIMARY KEY,
                name       TEXT,
                py         TEXT,   -- 拼音首字母(wllx = 蔚蓝锂芯)
                py_full    TEXT,   -- 全拼(wllanlixin), 便于输全拼也能搜
                kind       TEXT,
                market     TEXT,
                updated_at TEXT DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_grid_symbol_py ON grid_symbol(py);
            CREATE INDEX IF NOT EXISTS idx_grid_symbol_name ON grid_symbol(name);
            """
        )
        # 老库补列(建表语句的 IF NOT EXISTS 不会改已存在的表)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(grid_meta)")}
        if "schema_ver" not in cols:
            conn.execute("ALTER TABLE grid_meta ADD COLUMN schema_ver INTEGER")
        saved_cols = {r[1] for r in conn.execute("PRAGMA table_info(grid_saved)")}
        if "keep_lots" not in saved_cols:
            conn.execute("ALTER TABLE grid_saved ADD COLUMN keep_lots INTEGER DEFAULT 0")
        conn.commit()
    finally:
        conn.close()
    _init_done = True
