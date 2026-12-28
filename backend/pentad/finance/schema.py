"""事实数据 schema：L1 原始行情 + 排名。"""

from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS etfs (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    fund_type TEXT,
    list_date TEXT,
    track_index TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    last_seen_at TEXT,
    delisted_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS etf_daily (
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    open REAL, close REAL, high REAL, low REAL, volume REAL,
    raw_close REAL,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_daily_code_date ON etf_daily (code, date);
CREATE TABLE IF NOT EXISTS etf_shares (
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    shares_yi REAL,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_shares_code_date ON etf_shares (code, date);
-- 份额跳变甄别结果: method='split' 是折算/合并(份额整倍变、价格反向缩), 'flow' 是真实申赎。
-- 折算在前复权价格上不可见, 只能靠未复权/前复权比值台阶确认, 否则会被当成巨额申购。
CREATE TABLE IF NOT EXISTS etf_share_scale (
    code TEXT NOT NULL,
    date TEXT NOT NULL,
    ratio REAL NOT NULL,
    method TEXT NOT NULL,
    detected_at TEXT,
    PRIMARY KEY (code, date)
);
CREATE INDEX IF NOT EXISTS idx_share_scale_date ON etf_share_scale (date);
-- 公司行为/复权事件: qfq 是移动序列, 每次分红/折算都会重算除权日前历史。
-- 事件用仿射变换表达: 除权日前 qfq = factor * qfq_stored + offset (现金分红 offset=-D, 拆分 factor=1/r)。
CREATE TABLE IF NOT EXISTS etf_adjust_event (
    code TEXT NOT NULL,
    ex_date TEXT NOT NULL,
    kind TEXT NOT NULL,
    factor REAL NOT NULL DEFAULT 1.0,
    offset REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL,
    evidence_json TEXT,
    detected_at TEXT NOT NULL,
    applied_at TEXT,
    applied_factor REAL,
    applied_offset REAL,
    basis_version TEXT,
    note TEXT,
    PRIMARY KEY (code, ex_date)
);
CREATE INDEX IF NOT EXISTS idx_adjust_event_code_date ON etf_adjust_event (code, ex_date);
CREATE INDEX IF NOT EXISTS idx_adjust_event_date ON etf_adjust_event (ex_date);
CREATE INDEX IF NOT EXISTS idx_adjust_event_pending ON etf_adjust_event (applied_at);
-- 原始数据补丁/复权/折算引起的历史变化日志：供自检与自动派生修复消费。
CREATE TABLE IF NOT EXISTS etf_data_change (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    code TEXT,
    change_date TEXT,
    repair_from TEXT NOT NULL,
    detail TEXT,
    detected_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    repaired_at TEXT,
    repaired_until TEXT
);
CREATE INDEX IF NOT EXISTS idx_etf_data_change_status ON etf_data_change (status, repair_from);
-- 每只 ETF 的 qfq 基准是否可信: 只有 source_full_repair/seed/incremental_full_pull 才允许增量套用事件。
CREATE TABLE IF NOT EXISTS etf_adjust_state (
    code TEXT PRIMARY KEY,
    basis_kind TEXT NOT NULL,
    basis_version TEXT NOT NULL,
    basis_at TEXT NOT NULL,
    last_audit_at TEXT,
    last_audit_end TEXT,
    pending_reason TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS indices (
    code TEXT PRIMARY KEY,
    name TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS index_daily (
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    open REAL, close REAL, high REAL, low REAL,
    volume REAL, amount_yi REAL, cons_number REAL, pe REAL,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_index_daily_code_date ON index_daily (code, date);
CREATE TABLE IF NOT EXISTS ranking_daily (
    strategy TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    code TEXT NOT NULL,
    score REAL,
    rank INTEGER,
    in_pool INTEGER NOT NULL DEFAULT 1,
    status TEXT,
    shares_through TEXT,
    qfq_revision TEXT,
    rule_version TEXT NOT NULL,
    generated_at TEXT,
    PRIMARY KEY (strategy, signal_date, code)
);
CREATE INDEX IF NOT EXISTS idx_ranking_daily_date ON ranking_daily (strategy, signal_date, rank);
-- 每日排名运行槽位: 即使候选池为空也落一行, 用于区分“未计算”和“已计算但无排名”。
CREATE TABLE IF NOT EXISTS ranking_run (
    strategy TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    status TEXT NOT NULL,
    rows_total INTEGER NOT NULL DEFAULT 0,
    universe INTEGER,
    shares_through TEXT,
    qfq_revision TEXT,
    rule_version TEXT NOT NULL,
    data_through TEXT,
    duration_ms INTEGER,
    error TEXT,
    generated_at TEXT NOT NULL,
    PRIMARY KEY (strategy, signal_date)
);
CREATE INDEX IF NOT EXISTS idx_ranking_run_date ON ranking_run (strategy, signal_date, status);
-- 静态 ETF 分类清单：由代码库静态 CSV 同步而来，运行期只读，不含规则或确认状态。
CREATE TABLE IF NOT EXISTS etf_category (
    code TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    industry TEXT,
    board TEXT
);
CREATE INDEX IF NOT EXISTS idx_etf_category_category ON etf_category (category);
-- 静态行业暴露：一只行业主题 ETF 对多个行业的暴露权重（合计 1）；来自代码库静态 CSV。
CREATE TABLE IF NOT EXISTS etf_industry_exposure (
    code TEXT NOT NULL,
    industry TEXT NOT NULL,
    weight REAL NOT NULL,
    PRIMARY KEY (code, industry)
);
CREATE INDEX IF NOT EXISTS idx_etf_industry_exposure_industry ON etf_industry_exposure (industry);
-- 分类元数据：网页可增删改查的分类/行业/板块选项与板块关联行业；首次由代码默认值播种。
CREATE TABLE IF NOT EXISTS etf_category_option (
    value TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 100,
    allow_industry INTEGER NOT NULL DEFAULT 0,
    allow_board INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS etf_industry_option (
    value TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 100
);
CREATE TABLE IF NOT EXISTS etf_board_option (
    value TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 100
);
CREATE TABLE IF NOT EXISTS etf_board_industry_link (
    board TEXT NOT NULL,
    industry TEXT NOT NULL,
    PRIMARY KEY (board, industry)
);
CREATE INDEX IF NOT EXISTS idx_etf_board_industry_industry ON etf_board_industry_link (industry);
-- 排名因子明细: 与 ranking_daily 同一天同一次计算落库, 页面展开只读, 不再现算。
CREATE TABLE IF NOT EXISTS ranking_detail_daily (
    strategy TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    qfq_revision TEXT,
    payload BLOB NOT NULL,
    PRIMARY KEY (strategy, signal_date)
);
CREATE TABLE IF NOT EXISTS etf_flow_daily (
    date TEXT NOT NULL,
    code TEXT NOT NULL,
    name TEXT,
    category TEXT,
    delta_shares_yi REAL NOT NULL,
    price REAL,
    amt_yi REAL NOT NULL,
    split_adj INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_etf_flow_date ON etf_flow_daily (date);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    from pentad.finance.data import store as macro_store
    from pentad.finance.marketdata.repositories import categories as category_repo
    from pentad.finance.marketdata.repositories import exposures as exposure_repo
    from pentad.finance.marketdata.repositories import metadata as metadata_repo

    macro_store.ensure_schema(conn)
    category_repo.ensure_category_schema(conn)
    exposure_repo.ensure_exposure_schema(conn)
    metadata_repo.ensure_metadata_schema(conn)
