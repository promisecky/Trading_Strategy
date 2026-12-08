from __future__ import annotations

import sqlite3

from base.config import DB_PATH


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    # 性能调优(本机内存仅 1.6G, 长期 swap, 大库扫描易抖动):
    # - synchronous=NORMAL: WAL 下安全(断电最多丢最后未 checkpoint 的事务, 不损坏库),
    #   省去每次 commit 的 fsync, 明显加速批量写入/定时任务。
    # - mmap_size=128M: 只读页走文件映射, 与 OS 页缓存共享; 内存紧张时 clean 页
    #   可直接回收而不进 swap(比增大匿名 cache_size 更省内存)。实测大库
    #   单股K线查询 38ms→3ms。取 128M(库约253M)适中, 避免过度映射。
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA mmap_size=134217728")
    return conn


def init_db() -> None:
    conn = get_connection()
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS etf_daily (
                date            TEXT NOT NULL,
                code            TEXT NOT NULL,
                name            TEXT,
                idx_name        TEXT,
                close_price     REAL,
                change_pct      REAL,
                volume          REAL,
                volume_ma20     REAL,
                volume_ratio    REAL,
                shares_yi       REAL,
                shares_delta_yi REAL,
                shares_delta_pct REAL,
                vol_prob        REAL,
                dir_prob        REAL,
                share_prob      REAL,
                composite_prob  REAL,
                idx_chg         REAL,
                signal_level    TEXT,
                price_position  REAL,
                trade_direction TEXT,
                created_at      TEXT DEFAULT (datetime('now','localtime')),
                updated_at      TEXT DEFAULT (datetime('now','localtime')),
                PRIMARY KEY (date, code)
            );

            CREATE INDEX IF NOT EXISTS idx_daily_code ON etf_daily(code);
            CREATE INDEX IF NOT EXISTS idx_daily_date ON etf_daily(date);

            CREATE TABLE IF NOT EXISTS etf_realtime (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp       TEXT NOT NULL,
                code            TEXT NOT NULL,
                price           REAL,
                change_pct      REAL,
                volume_hand     REAL,
                volume_ratio    REAL,
                vol_prob        REAL,
                dir_prob        REAL,
                share_prob      REAL,
                composite_prob  REAL,
                signal_level    TEXT,
                premium_pct     REAL,
                price_position  REAL,
                trade_direction TEXT,
                created_at      TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE INDEX IF NOT EXISTS idx_rt_code_ts ON etf_realtime(code, timestamp);
            CREATE INDEX IF NOT EXISTS idx_rt_ts ON etf_realtime(timestamp);

            CREATE TABLE IF NOT EXISTS market_turnover (
                date            TEXT PRIMARY KEY,
                sh_amount_yi    REAL,
                sz_amount_yi    REAL,
                total_amount_yi REAL,
                created_at      TEXT DEFAULT (datetime('now','localtime')),
                updated_at      TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS margin_trading (
                date            TEXT PRIMARY KEY,
                fin_balance_yi  REAL,
                loan_balance_yi REAL,
                fin_buy_yi      REAL,
                source          TEXT,
                created_at      TEXT DEFAULT (datetime('now','localtime')),
                updated_at      TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS trade_calendar (
                date        TEXT PRIMARY KEY,
                created_at  TEXT DEFAULT (datetime('now','localtime')),
                etf_daily_ok INTEGER NOT NULL DEFAULT 0,
                shares_ok    INTEGER NOT NULL DEFAULT 0,
                turnover_ok  INTEGER NOT NULL DEFAULT 0,
                margin_ok    INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS settings (
                key        TEXT PRIMARY KEY,
                value      TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now','localtime'))
            );

            -- ETF 监控清单(动态管理): config.ETFS 仅为运行时镜像, 本表为真源
            CREATE TABLE IF NOT EXISTS etfs (
                code       TEXT PRIMARY KEY,
                name       TEXT NOT NULL,
                idx        TEXT NOT NULL DEFAULT '',
                market     TEXT NOT NULL,
                created_at TEXT DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS intraday_turnover (
                timestamp   TEXT PRIMARY KEY,
                amount_yi   REAL,
                est_amount_yi REAL,
                created_at  TEXT DEFAULT (datetime('now','localtime'))
            );

            -- 一级退出监测: 限售解禁(未来供给压力)
            CREATE TABLE IF NOT EXISTS unlock_events (
                date            TEXT NOT NULL,
                code            TEXT NOT NULL,
                name            TEXT,
                unlock_type     TEXT,
                shares          REAL,
                market_value    REAL,
                ratio_pct       REAL,
                pre20_chg       REAL,
                post20_chg      REAL,
                created_at      TEXT DEFAULT (datetime('now','localtime')),
                PRIMARY KEY (date, code)
            );
            CREATE INDEX IF NOT EXISTS idx_unlock_date ON unlock_events(date);

            -- 一级退出监测: 股东/高管减持(实际退出)
            CREATE TABLE IF NOT EXISTS reduction_events (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                date            TEXT NOT NULL,
                code            TEXT NOT NULL,
                name            TEXT,
                holder          TEXT,
                role            TEXT,
                shares_delta    REAL,
                price           REAL,
                amount          REAL,
                ratio_pct       REAL,
                reason          TEXT,
                created_at      TEXT DEFAULT (datetime('now','localtime')),
                UNIQUE (date, code, holder, shares_delta)
            );
            CREATE INDEX IF NOT EXISTS idx_reduction_date ON reduction_events(date);

            -- 一级退出监测: 新股发行(供给节奏)
            CREATE TABLE IF NOT EXISTS ipo_events (
                code            TEXT PRIMARY KEY,
                name            TEXT,
                board           TEXT,
                exchange        TEXT,
                issue_date      TEXT,
                list_date       TEXT,
                price           REAL,
                total_shares    REAL,
                pe              REAL,
                created_at      TEXT DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_ipo_issue ON ipo_events(issue_date);

            CREATE TABLE IF NOT EXISTS supply_meta (
                key        TEXT PRIMARY KEY,
                value      TEXT,
                updated_at TEXT DEFAULT (datetime('now','localtime'))
            );
        """)
        _migrate_add_direction_columns(conn)
        _migrate_add_ohlc_columns(conn)
        _migrate_add_calendar_slot_columns(conn)
        _migrate_add_share_adjust_column(conn)
        _migrate_drop_etf_kline(conn)
        _migrate_add_value_tables(conn)
        _migrate_add_value_dividend_split(conn)
        _migrate_add_bottom_tables(conn)
        conn.commit()
    finally:
        conn.close()


def _migrate_add_direction_columns(conn: sqlite3.Connection) -> None:
    for table in ("etf_daily", "etf_realtime"):
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if "price_position" not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN price_position REAL")
        if "trade_direction" not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN trade_direction TEXT")


def _migrate_add_ohlc_columns(conn: sqlite3.Connection) -> None:
    """etf_daily 增加真实开高低收列(上影/下影线需要真实 high/low)。"""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(etf_daily)")}
    for col in ("open_price", "high_price", "low_price"):
        if col not in existing:
            conn.execute(f"ALTER TABLE etf_daily ADD COLUMN {col} REAL")


def _migrate_add_calendar_slot_columns(conn: sqlite3.Connection) -> None:
    """trade_calendar 增加数据槽位覆盖属性列(交易日历即填充槽: 每天标注四个
    数据源是否已覆盖, 见 scheduler/calendar_slots.py)。"""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(trade_calendar)")}
    for col in ("etf_daily_ok", "shares_ok", "turnover_ok", "margin_ok"):
        if col not in existing:
            conn.execute(f"ALTER TABLE trade_calendar ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")


def _migrate_add_share_adjust_column(conn: sqlite3.Connection) -> None:
    """etf_daily 增加份额折算标记列: 非 NULL 表示该日为份额折算/合并日,
    存放折算比例 k(>1 拆分、<1 合并), 当日份额变化不计入申赎。

    依据: 折算按 k 改变份额但不涉及资金, 若不标记会被当成天量申赎
    (515880 2026-07-03 的 2:1 折算曾被记为 +333.13 亿份申购)。
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(etf_daily)")}
    if "share_adjust" not in existing:
        conn.execute("ALTER TABLE etf_daily ADD COLUMN share_adjust REAL")


def _migrate_drop_etf_kline(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS etf_kline")


def _migrate_add_value_dividend_split(conn: sqlite3.Connection) -> None:
    """value_dividend 增加送转因子列(10送3→1.3, 无送转=1.0)。

    依据: 2026-11-21 对抗性审计后收益空间改为 RAW+分红表重建的乘除红利再投资 TR,
    送转与现金分红同除权日改变复权因子, 必须与 dps 同表存行(adjust.rebuild_tr_rows)。
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(value_dividend)")}
    if existing and "split_factor" not in existing:
        conn.execute("ALTER TABLE value_dividend ADD COLUMN split_factor REAL NOT NULL DEFAULT 1.0")


def _migrate_add_value_tables(conn: sqlite3.Connection) -> None:
    """价值回归策略独立表(与 ETF 表隔离): 个股信息/分红/ROE/PE/K线/季度池。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS value_stock_info (
            code            TEXT PRIMARY KEY,
            name            TEXT,
            industry        TEXT,
            total_shares_yi REAL,
            updated_at      TEXT DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS value_dividend (
            code          TEXT NOT NULL,
            fiscal_year   INTEGER NOT NULL,
            seq           INTEGER NOT NULL DEFAULT 0,
            dps           REAL,
            announce_date TEXT,
            ex_date       TEXT,
            PRIMARY KEY (code, fiscal_year, seq)
        );
        CREATE TABLE IF NOT EXISTS value_roe (
            code          TEXT NOT NULL,
            fiscal_year   INTEGER NOT NULL,
            roe           REAL,
            disclose_date TEXT,
            PRIMARY KEY (code, fiscal_year)
        );
        CREATE TABLE IF NOT EXISTS value_pe (
            code   TEXT NOT NULL,
            date   TEXT NOT NULL,
            pe_ttm REAL,
            PRIMARY KEY (code, date)
        );
        CREATE TABLE IF NOT EXISTS value_kline (
            code   TEXT NOT NULL,
            date   TEXT NOT NULL,
            open   REAL,
            close  REAL,
            high   REAL,
            low    REAL,
            aopen  REAL,
            aclose REAL,
            ahigh  REAL,
            alow   REAL,
            PRIMARY KEY (code, date)
        );
        CREATE TABLE IF NOT EXISTS value_pool (
            rebuild_date TEXT NOT NULL,
            code         TEXT NOT NULL,
            gates_json   TEXT,
            PRIMARY KEY (rebuild_date, code)
        );
        """
    )
    # 存量表补列(新建库上方 CREATE 已含; ALTER 重复执行报重复列则忽略)
    for col in ("high", "low", "aopen", "aclose", "ahigh", "alow"):
        try:
            conn.execute(f"ALTER TABLE value_kline ADD COLUMN {col} REAL")
        except sqlite3.OperationalError:
            pass
    # 部分索引: 仅索引"缺 HFQ 复权价"的行。双价迁移完成后该集合恒为空(实测0/123万),
    # 使 codes_missing_adj() 由全表扫 123万行(~11s)降为走空索引(~0s);
    # 新股入池若有未迁移行会落入本索引, 正确性不变。须在补列后建(依赖 aopen 等列)。
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_vk_missing_adj ON value_kline(code) "
        "WHERE aopen IS NULL OR aclose IS NULL OR ahigh IS NULL OR alow IS NULL"
    )
    # value_dividend 口径升级: 每笔分红独立存行(同财年中期+年报多笔), 主键加 seq;
    # 存量行 seq=0 平移, 同时归一历史 "NaT" 脏字符串为 ""(重拉前的过渡态)
    div_cols = {row[1] for row in conn.execute("PRAGMA table_info(value_dividend)")}
    if "seq" not in div_cols:
        conn.executescript(
            """
            CREATE TABLE value_dividend_new (
                code          TEXT NOT NULL,
                fiscal_year   INTEGER NOT NULL,
                seq           INTEGER NOT NULL DEFAULT 0,
                dps           REAL,
                announce_date TEXT,
                ex_date       TEXT,
                PRIMARY KEY (code, fiscal_year, seq)
            );
            INSERT INTO value_dividend_new(code, fiscal_year, seq, dps, announce_date, ex_date)
                SELECT code, fiscal_year, 0, dps,
                       CASE WHEN announce_date = 'NaT' THEN '' ELSE announce_date END,
                       CASE WHEN ex_date = 'NaT' THEN '' ELSE ex_date END
                FROM value_dividend;
            DROP TABLE value_dividend;
            ALTER TABLE value_dividend_new RENAME TO value_dividend;
            """
        )
    conn.execute("UPDATE value_dividend SET announce_date='' WHERE announce_date='NaT'")
    conn.execute("UPDATE value_dividend SET ex_date='' WHERE ex_date='NaT'")
    conn.commit()


def _migrate_add_bottom_tables(conn: sqlite3.Connection) -> None:
    """寻底策略独立表(与 ETF/价值回归隔离): 双指数日表 + 元信息。
    eq_close=沪深300全收益 H00300, bond_close=二级债基类别指数(申万807240);
    两列独立更新(COALESCE upsert), 齐备日才进策略序列。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS bottom_index (
            date       TEXT PRIMARY KEY,
            eq_close   REAL,
            bond_close REAL
        );
        CREATE TABLE IF NOT EXISTS bottom_meta (
            key        TEXT PRIMARY KEY,
            value      TEXT,
            updated_at TEXT DEFAULT (datetime('now','localtime'))
        );
        """
    )
