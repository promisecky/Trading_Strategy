"""rankings 域 schema：每日排名三张表（表名字典）。"""

from __future__ import annotations

import sqlite3

T_RANKING_DAILY = "ranking_daily"
T_RANKING_RUN = "ranking_run"
T_RANKING_DETAIL_DAILY = "ranking_detail_daily"

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {T_RANKING_DAILY} (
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
CREATE INDEX IF NOT EXISTS idx_ranking_daily_date ON {T_RANKING_DAILY} (strategy, signal_date, rank);
-- 每日排名运行槽位: 即使候选池为空也落一行, 用于区分“未计算”和“已计算但无排名”。
CREATE TABLE IF NOT EXISTS {T_RANKING_RUN} (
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
CREATE INDEX IF NOT EXISTS idx_ranking_run_date ON {T_RANKING_RUN} (strategy, signal_date, status);
-- 排名因子明细: 与 ranking_daily 同一天同一次计算落库, 页面展开只读, 不再现算。
CREATE TABLE IF NOT EXISTS {T_RANKING_DETAIL_DAILY} (
    strategy TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    qfq_revision TEXT,
    payload BLOB NOT NULL,
    PRIMARY KEY (strategy, signal_date)
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
