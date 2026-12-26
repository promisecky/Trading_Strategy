"""ETF 分类与拆分规则的只读配置读模型。

供分类页面展示全部静态知识：数据覆盖、拆分风险参数、执行 clean 规则与版本。
本模块只读数据库和代码常量，不写表、不触发计算。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.marketdata.repositories import categories as category_repo
from pentad.finance.marketdata.repositories import exposures as exposure_repo
from pentad.finance.rankings import split_risk
from pentad.finance.rankings.constants import (
    ATTACK_RULE_VERSION,
    CORE_ANCHOR,
    DEFENSE_RULE_VERSION,
    ENTRY_EVERY,
    ENTRY_OFFSET,
    HOLD_BUFFER_RANK,
    HOLD_TOP,
    REBALANCE_EVERY,
    REBALANCE_OFFSET,
)
from pentad.finance.rankings.market_split_factor import (
    SPLIT_MARKET_PENALTY_CAP,
    SPLIT_MARKET_PENALTY_PER_ETF,
    SPLIT_MARKET_WINDOW_DAYS,
)


def category_config(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """返回分类/暴露静态清单覆盖、拆分风险规则参数与版本信息。"""
    conn = conn or get_conn()
    category_summary = category_repo.summary(conn)
    exposure_summary = exposure_repo.exposure_summary(conn)
    static_categories = category_repo.load_static_categories()
    board_broad_counts: dict[str, int] = {}
    large_broad_count = 0
    for row in conn.execute(
        "SELECT board, COUNT(*) FROM etf_category WHERE category='broad' GROUP BY board"
    ):
        board = str(row[0]) if row[0] not in (None, "") else None
        count = int(row[1] or 0)
        if board is None:
            large_broad_count += count
        else:
            board_broad_counts[board] = count
    pending_changes = int(
        conn.execute(
            "SELECT COUNT(*) FROM etf_data_change WHERE status='pending'"
        ).fetchone()[0]
    )
    return {
        "static": {
            "category_file": "backend/app/finance/marketdata/etf_categories_static.csv",
            "exposure_file": "backend/app/finance/marketdata/etf_industry_exposures_static.csv",
            "category_rows": len(static_categories),
            "industry_theme_codes": category_summary["category_counts"].get(
                "industry_theme", 0
            ),
            "exposure_codes": exposure_summary["total"],
            "exposure_rows": exposure_summary["exposure_rows"],
            "multi_codes": exposure_summary["multi"],
            "single_codes": exposure_summary["single"],
            "pending_changes": pending_changes,
            "category_revision": category_repo.category_revision(conn),
        },
        "rules": {
            "attack_rule_version": ATTACK_RULE_VERSION,
            "defense_rule_version": DEFENSE_RULE_VERSION,
            "allweather_rule_version": ALLWEATHER_RULE_VERSION,
            "core_anchor": CORE_ANCHOR,
            "rebalance_every": REBALANCE_EVERY,
            "rebalance_offset": REBALANCE_OFFSET,
            "entry_every": ENTRY_EVERY,
            "entry_offset": ENTRY_OFFSET,
            "hold_top": HOLD_TOP,
            "hold_buffer_rank": HOLD_BUFFER_RANK,
            "split_active_days": split_risk.SPLIT_ACTIVE_DAYS,
            "split_hot_r60": split_risk.SPLIT_HOT_R60,
            "split_near_high_dd": split_risk.SPLIT_NEAR_HIGH_DD,
            "split_high_min_bars": split_risk.SPLIT_HIGH_MIN_BARS,
            "split_min_r60_bars": split_risk.SPLIT_MIN_R60_BARS,
            "split_batch_window": split_risk.SPLIT_BATCH_WINDOW,
            "split_batch_min_industries": split_risk.SPLIT_BATCH_MIN_INDUSTRIES,
            "split_industry_penalty": split_risk.SPLIT_INDUSTRY_PENALTY,
            "board_split_penalty": split_risk.BOARD_SPLIT_PENALTY,
            "split_exposure_threshold": split_risk.SPLIT_EXPOSURE_THRESHOLD,
            "split_market_window_days": SPLIT_MARKET_WINDOW_DAYS,
            "split_market_penalty_per_etf": SPLIT_MARKET_PENALTY_PER_ETF,
            "split_market_penalty_cap": SPLIT_MARKET_PENALTY_CAP,
        },
        "board_broad_counts": board_broad_counts,
        "large_broad_count": large_broad_count,
    }
