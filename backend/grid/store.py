"""日K网格工作台存储层: grid_kline / grid_meta。

表结构由本模块 init_tables() 自建(CREATE TABLE IF NOT EXISTS, 幂等), 不改动
base/store/database.py —— 遵循"新策略独立隔离"原则。

存储口径:
  open/high/low/close = 数据源原始成交价(**不复权**), 网格线必须落在真实价位上;
  prev_close = 核实后的"当日前收"(由不复权/前复权比值反推, 已含除权调整);
  adj_factor = 当日前收 ÷ 上一交易日收盘(1.0 = 价格连续);
  prev_close 为 NULL 表示该日无法核实(复权序列缺失), 遇大跳空须拦截。
"""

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
                created_at    TEXT DEFAULT (datetime('now','localtime')),
                updated_at    TEXT DEFAULT (datetime('now','localtime'))
            );
            """
        )
        # 老库补列(建表语句的 IF NOT EXISTS 不会改已存在的表)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(grid_meta)")}
        if "schema_ver" not in cols:
            conn.execute("ALTER TABLE grid_meta ADD COLUMN schema_ver INTEGER")
        conn.commit()
    finally:
        conn.close()
    _init_done = True


def replace_kline(code: str, rows: list[tuple], source: str) -> int:
    """整段替换(唯一代码维度): rows=(date, open, high, low, close, volume, prev_close, adj_factor)。"""
    init_tables()
    conn = get_connection()
    try:
        conn.execute("DELETE FROM grid_kline WHERE code=?", (code,))
        conn.executemany(
            """INSERT OR REPLACE INTO grid_kline
               (code, date, open, high, low, close, volume, prev_close, adj_factor, source)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            [(code, r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], source) for r in rows],
        )
        conn.commit()
    finally:
        conn.close()
    return len(rows)


def get_kline(code: str, start: str | None = None, end: str | None = None) -> list[dict]:
    init_tables()
    sql = "SELECT date, open, high, low, close, volume, prev_close, adj_factor FROM grid_kline WHERE code=?"
    args: list = [code]
    if start:
        sql += " AND date>=?"
        args.append(start)
    if end:
        sql += " AND date<=?"
        args.append(end)
    sql += " ORDER BY date"
    conn = get_connection()
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def upsert_meta(meta: dict) -> None:
    init_tables()
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO grid_meta(code, name, kind, tick, lot, source, first_date, last_date, rows, notes, schema_ver, fetched_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))
               ON CONFLICT(code) DO UPDATE SET
                 name=excluded.name, kind=excluded.kind, tick=excluded.tick, lot=excluded.lot,
                 source=excluded.source, first_date=excluded.first_date, last_date=excluded.last_date,
                 rows=excluded.rows, notes=excluded.notes, schema_ver=excluded.schema_ver,
                 fetched_at=excluded.fetched_at""",
            (
                meta["code"], meta.get("name"), meta.get("kind"), meta.get("tick"), meta.get("lot"),
                meta.get("source"), meta.get("first_date"), meta.get("last_date"),
                meta.get("rows"), meta.get("notes"), meta.get("schema_ver"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_meta(code: str) -> dict | None:
    init_tables()
    conn = get_connection()
    try:
        r = conn.execute("SELECT * FROM grid_meta WHERE code=?", (code,)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


# ---------------------------------------------------------------- 保存的方案

_SAVED_FIELDS = ("title", "code", "name", "sel_start", "sel_end", "replay_start", "capital",
                 "commission_bp", "min_commission", "slippage_bp", "stamp_tax_bp",
                 "stop_mode", "stop_pct")


def list_saved() -> list[dict]:
    init_tables()
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM grid_saved ORDER BY updated_at DESC, id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_saved(item: dict) -> dict:
    """同一个 代码+区间+回放日 重复保存时覆盖旧记录(避免列表里一堆一模一样的小卡片)。"""
    init_tables()
    conn = get_connection()
    try:
        dup = conn.execute(
            "SELECT id FROM grid_saved WHERE code=? AND sel_start=? AND sel_end=? AND replay_start=?",
            (item["code"], item["sel_start"], item["sel_end"], item["replay_start"]),
        ).fetchone()
        vals = [item.get(f) for f in _SAVED_FIELDS]
        if dup:
            sets = ", ".join(f"{f}=?" for f in _SAVED_FIELDS)
            conn.execute(
                f"UPDATE grid_saved SET {sets}, updated_at=datetime('now','localtime') WHERE id=?",
                (*vals, dup["id"]),
            )
            new_id = dup["id"]
        else:
            cols = ", ".join(_SAVED_FIELDS)
            marks = ", ".join("?" for _ in _SAVED_FIELDS)
            cur = conn.execute(f"INSERT INTO grid_saved({cols}) VALUES({marks})", vals)
            new_id = cur.lastrowid
        conn.commit()
        r = conn.execute("SELECT * FROM grid_saved WHERE id=?", (new_id,)).fetchone()
        return dict(r) if r else {}
    finally:
        conn.close()


def delete_saved(item_id: int) -> bool:
    init_tables()
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM grid_saved WHERE id=?", (item_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()