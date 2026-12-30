"""allweather 域 schema：全天候四表 + 伴生策略四表（统一模板：表名字典 + DDL + 迁移 + ensure）。"""

from __future__ import annotations

import sqlite3

# 历史结果版本键（存于 app_meta）；store 读写。
HISTORY_REVISION_KEY = "allweather_history_revision"

# 与全天候并行的伴生策略：纯进攻 / 纯防守 / 牛攻熊空；共用 strategy_* 四张表，以 strategy 列区分。
PURE_ATTACK = "pure_attack"
PURE_DEFENSE = "pure_defense"
ATTACK_CASH = "attack_cash"
PEER_STRATEGIES: tuple[str, ...] = (PURE_ATTACK, PURE_DEFENSE, ATTACK_CASH)

STATE_HISTORY_COLUMNS: tuple[str, ...] = (
    "date",
    "state_before",
    "state",
    "regime",
    "is_due",
    "is_rebalance",
    "reason",
    "last_rebalance_date",
    "days_since_rebalance",
    "nav_start",
    "nav",
    "day_return",
    "contribution_sum",
    "cash_weight_start",
    "cash_weight",
    "overlay_exposure_start",
    "overlay_exposure",
    "overlay_vol20",
    "theme_risk_multiplier",
    "split_consensus_active",
    "split_consensus_industries",
    "split_consensus_market_factor",
    "split_consensus_industry_factor",
    "positions_count",
    "turnover",
    "segment_start_date",
    "segment_start_nav",
    "segment_return",
    "closed_segment_return",
    "macro_date",
    "breadth60",
    "breadth_threshold",
    "up_ratio_ma10",
    "hs300_close",
    "hs300_ma250",
    "hs300_below_ma250",
    "risk_condition",
    "data_status",
    "data_note",
    "rule_version",
    "qfq_revision",
)

# ---- 表名字典 ----
T_ALLWEATHER_STATE_DAILY = "allweather_state_daily"
T_ALLWEATHER_POSITION_DAILY = "allweather_position_daily"
T_ALLWEATHER_PNL_DAILY = "allweather_pnl_daily"
T_ALLWEATHER_TRADE_LEDGER = "allweather_trade_ledger"
T_STRATEGY_STATE_DAILY = "strategy_state_daily"
T_STRATEGY_POSITION_DAILY = "strategy_position_daily"
T_STRATEGY_PNL_DAILY = "strategy_pnl_daily"
T_STRATEGY_TRADE_LEDGER = "strategy_trade_ledger"

# ---- 建表 DDL ----
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {T_ALLWEATHER_STATE_DAILY} (
    date TEXT PRIMARY KEY,
    state_before TEXT NOT NULL,
    state TEXT NOT NULL,
    regime TEXT,
    is_due INTEGER NOT NULL DEFAULT 0,
    is_rebalance INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    last_rebalance_date TEXT,
    days_since_rebalance INTEGER,
    nav_start REAL,
    nav REAL NOT NULL,
    day_return REAL,
    contribution_sum REAL,
    cash_weight_start REAL,
    cash_weight REAL,
    overlay_exposure_start REAL,
    overlay_exposure REAL,
    overlay_vol20 REAL,
    theme_risk_multiplier REAL,
    split_consensus_active INTEGER,
    split_consensus_industries TEXT,
    split_consensus_market_factor REAL,
    split_consensus_industry_factor REAL,
    positions_count INTEGER,
    turnover REAL,
    segment_start_date TEXT,
    segment_start_nav REAL,
    segment_return REAL,
    closed_segment_return REAL,
    macro_date TEXT,
    breadth60 REAL,
    breadth_threshold REAL,
    up_ratio_ma10 REAL,
    hs300_close REAL,
    hs300_ma250 REAL,
    hs300_below_ma250 INTEGER,
    risk_condition INTEGER,
    data_status TEXT,
    data_note TEXT,
    rule_version TEXT NOT NULL,
    qfq_revision TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS {T_ALLWEATHER_POSITION_DAILY} (
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    sleeve TEXT NOT NULL,
    weight REAL NOT NULL,
    close REAL,
    price_date TEXT,
    stale INTEGER NOT NULL DEFAULT 0,
    entry_date TEXT,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_allweather_position_code_date
    ON allweather_position_daily(code, date);

CREATE TABLE IF NOT EXISTS {T_ALLWEATHER_PNL_DAILY} (
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    sleeve TEXT NOT NULL,
    weight_start REAL NOT NULL,
    close_start REAL,
    close_end REAL,
    day_return REAL,
    contribution REAL NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_allweather_pnl_code_date
    ON allweather_pnl_daily(code, date);

CREATE TABLE IF NOT EXISTS {T_ALLWEATHER_TRADE_LEDGER} (
    date TEXT NOT NULL,
    seq INTEGER NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    action TEXT NOT NULL,
    prev_weight REAL NOT NULL,
    target_weight REAL NOT NULL,
    delta_weight REAL NOT NULL,
    price REAL,
    price_date TEXT,
    stale INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    PRIMARY KEY (date, seq)
);
CREATE INDEX IF NOT EXISTS idx_allweather_trade_code_date
    ON allweather_trade_ledger(code, date);
"""


PEER_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {T_STRATEGY_STATE_DAILY} (
    strategy TEXT NOT NULL,
    date TEXT NOT NULL,
    state_before TEXT NOT NULL,
    state TEXT NOT NULL,
    regime TEXT,
    is_due INTEGER NOT NULL DEFAULT 0,
    is_rebalance INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    last_rebalance_date TEXT,
    days_since_rebalance INTEGER,
    nav_start REAL,
    nav REAL NOT NULL,
    day_return REAL,
    contribution_sum REAL,
    cash_weight_start REAL,
    cash_weight REAL,
    overlay_exposure_start REAL,
    overlay_exposure REAL,
    overlay_vol20 REAL,
    theme_risk_multiplier REAL,
    split_consensus_active INTEGER,
    split_consensus_industries TEXT,
    split_consensus_market_factor REAL,
    split_consensus_industry_factor REAL,
    positions_count INTEGER,
    turnover REAL,
    segment_start_date TEXT,
    segment_start_nav REAL,
    segment_return REAL,
    closed_segment_return REAL,
    macro_date TEXT,
    breadth60 REAL,
    breadth_threshold REAL,
    up_ratio_ma10 REAL,
    hs300_close REAL,
    hs300_ma250 REAL,
    hs300_below_ma250 INTEGER,
    risk_condition INTEGER,
    data_status TEXT,
    data_note TEXT,
    rule_version TEXT NOT NULL,
    qfq_revision TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (strategy, date)
);

CREATE TABLE IF NOT EXISTS {T_STRATEGY_POSITION_DAILY} (
    strategy TEXT NOT NULL,
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    sleeve TEXT NOT NULL,
    weight REAL NOT NULL,
    close REAL,
    price_date TEXT,
    stale INTEGER NOT NULL DEFAULT 0,
    entry_date TEXT,
    PRIMARY KEY (strategy, date, code)
);
CREATE INDEX IF NOT EXISTS idx_strategy_position_code_date
    ON strategy_position_daily(strategy, code, date);

CREATE TABLE IF NOT EXISTS {T_STRATEGY_PNL_DAILY} (
    strategy TEXT NOT NULL,
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    sleeve TEXT NOT NULL,
    weight_start REAL NOT NULL,
    close_start REAL,
    close_end REAL,
    day_return REAL,
    contribution REAL NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (strategy, date, code)
);
CREATE INDEX IF NOT EXISTS idx_strategy_pnl_code_date
    ON strategy_pnl_daily(strategy, code, date);

CREATE TABLE IF NOT EXISTS {T_STRATEGY_TRADE_LEDGER} (
    strategy TEXT NOT NULL,
    date TEXT NOT NULL,
    seq INTEGER NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    action TEXT NOT NULL,
    prev_weight REAL NOT NULL,
    target_weight REAL NOT NULL,
    delta_weight REAL NOT NULL,
    price REAL,
    price_date TEXT,
    stale INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    PRIMARY KEY (strategy, date, seq)
);
CREATE INDEX IF NOT EXISTS idx_strategy_trade_code_date
    ON strategy_trade_ledger(strategy, code, date);
"""

_STATE_MIGRATIONS = {
    "up_ratio_ma10": "REAL",
    "overlay_exposure_start": "REAL",
    "overlay_exposure": "REAL",
    "overlay_vol20": "REAL",
    "theme_risk_multiplier": "REAL",
    "split_consensus_active": "INTEGER",
    "split_consensus_industries": "TEXT",
    "split_consensus_market_factor": "REAL",
    "split_consensus_industry_factor": "REAL",
}


def _ensure_state_columns(conn: sqlite3.Connection, table: str) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    with conn:
        for name, ddl in _STATE_MIGRATIONS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def ensure_schema(conn: sqlite3.Connection) -> None:
    """建八张日度表（幂等）；首次建库时初始化历史修订号。

    history_revision 读写实现在 `allweather/data/store.py`，延迟导入避免环。
    """
    conn.executescript(SCHEMA)
    conn.executescript(PEER_SCHEMA)
    _ensure_state_columns(conn, T_ALLWEATHER_STATE_DAILY)
    _ensure_state_columns(conn, T_STRATEGY_STATE_DAILY)
    from pentad.finance.allweather.data.store import _bump_history_revision, history_revision

    if history_revision(conn) is None:
        with conn:
            _bump_history_revision(conn)




__all__ = [
    "HISTORY_REVISION_KEY",
    "STATE_HISTORY_COLUMNS",
    "PEER_STRATEGIES",
    "PURE_ATTACK",
    "PURE_DEFENSE",
    "ATTACK_CASH",
    "ensure_schema",
    "T_ALLWEATHER_STATE_DAILY",
    "T_ALLWEATHER_POSITION_DAILY",
    "T_ALLWEATHER_PNL_DAILY",
    "T_ALLWEATHER_TRADE_LEDGER",
    "T_STRATEGY_STATE_DAILY",
    "T_STRATEGY_POSITION_DAILY",
    "T_STRATEGY_PNL_DAILY",
    "T_STRATEGY_TRADE_LEDGER",
]
