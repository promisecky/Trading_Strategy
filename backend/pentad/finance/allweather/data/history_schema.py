"""全天候引擎的日度事实表：建表、单日写入、断点读取与区间清理。"""

from __future__ import annotations

import sqlite3

# 历史全天候结果被重写时递增，供记录页等只读缓存判断是否需要整体失效。
HISTORY_REVISION_KEY = "allweather_history_revision"

# 与全天候并行的伴生策略：纯进攻 / 纯防守 / 牛攻熊空；共用 strategy_* 四张表，以 strategy 列区分。
PURE_ATTACK = "pure_attack"
PURE_DEFENSE = "pure_defense"
ATTACK_CASH = "attack_cash"
PEER_STRATEGIES: tuple[str, ...] = (PURE_ATTACK, PURE_DEFENSE, ATTACK_CASH)

_STATE_HISTORY_COLUMNS: tuple[str, ...] = (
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

SCHEMA = """
CREATE TABLE IF NOT EXISTS allweather_state_daily (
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

CREATE TABLE IF NOT EXISTS allweather_position_daily (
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

CREATE TABLE IF NOT EXISTS allweather_pnl_daily (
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

CREATE TABLE IF NOT EXISTS allweather_trade_ledger (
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


PEER_SCHEMA = """
CREATE TABLE IF NOT EXISTS strategy_state_daily (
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

CREATE TABLE IF NOT EXISTS strategy_position_daily (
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

CREATE TABLE IF NOT EXISTS strategy_pnl_daily (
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

CREATE TABLE IF NOT EXISTS strategy_trade_ledger (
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
