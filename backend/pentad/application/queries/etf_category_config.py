"""ETF 分类与拆分规则的只读配置读模型。

供分类页面展示全部静态知识：数据覆盖、拆分风险参数、执行 clean 规则与版本。
本模块只读数据库和代码常量，不写表、不触发计算。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.core.db import get_conn
from pentad.finance.allweather_api import ALLWEATHER_RULE_VERSION
from pentad.finance.rankings_api import (
    ATTACK_RULE_VERSION,
    BOARD_SPLIT_PENALTY,
    CORE_ANCHOR,
    DEFENSE_RULE_VERSION,
    ENTRY_EVERY,
    ENTRY_OFFSET,
    HOLD_BUFFER_RANK,
    HOLD_TOP,
    REBALANCE_EVERY,
    REBALANCE_OFFSET,
    SPLIT_ACTIVE_DAYS,
    SPLIT_BATCH_MIN_INDUSTRIES,
    SPLIT_BATCH_WINDOW,
    SPLIT_EXPOSURE_THRESHOLD,
    SPLIT_HIGH_MIN_BARS,
    SPLIT_HOT_R60,
    SPLIT_INDUSTRY_PENALTY,
    SPLIT_MARKET_PENALTY_CAP,
    SPLIT_MARKET_PENALTY_PER_ETF,
    SPLIT_MARKET_WINDOW_DAYS,
    SPLIT_MIN_R60_BARS,
    SPLIT_NEAR_HIGH_DD,
)


def category_config(readers: Readers, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """返回分类/暴露静态清单覆盖、拆分风险规则参数与版本信息。

    数据覆盖统计经 `ClassificationReader` 只读聚合，规则常量全部来自 `rankings_api` /
    `allweather.api` re-export；不写表、不触发计算。
    """
    conn = conn or get_conn()
    catalog = readers.classification
    category_summary = catalog.classification_summary(conn)
    exposure_summary = catalog.exposure_summary(conn)
    static_categories = catalog.static_category_rows()
    board_broad_counts, large_broad_count = catalog.broad_board_counts(conn)
    pending_changes = readers.quality.pending_change_count(conn)
    return {
        "static": {
            "category_file": "backend/app/finance/classification/etf_categories_static.csv",
            "exposure_file": "backend/app/finance/classification/etf_industry_exposures_static.csv",
            "category_rows": len(static_categories),
            "industry_theme_codes": category_summary["category_counts"].get(
                "industry_theme", 0
            ),
            "exposure_codes": exposure_summary["total"],
            "exposure_rows": exposure_summary["exposure_rows"],
            "multi_codes": exposure_summary["multi"],
            "single_codes": exposure_summary["single"],
            "pending_changes": pending_changes,
            "category_revision": catalog.category_revision(conn),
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
            "split_active_days": SPLIT_ACTIVE_DAYS,
            "split_hot_r60": SPLIT_HOT_R60,
            "split_near_high_dd": SPLIT_NEAR_HIGH_DD,
            "split_high_min_bars": SPLIT_HIGH_MIN_BARS,
            "split_min_r60_bars": SPLIT_MIN_R60_BARS,
            "split_batch_window": SPLIT_BATCH_WINDOW,
            "split_batch_min_industries": SPLIT_BATCH_MIN_INDUSTRIES,
            "split_industry_penalty": SPLIT_INDUSTRY_PENALTY,
            "board_split_penalty": BOARD_SPLIT_PENALTY,
            "split_exposure_threshold": SPLIT_EXPOSURE_THRESHOLD,
            "split_market_window_days": SPLIT_MARKET_WINDOW_DAYS,
            "split_market_penalty_per_etf": SPLIT_MARKET_PENALTY_PER_ETF,
            "split_market_penalty_cap": SPLIT_MARKET_PENALTY_CAP,
        },
        "board_broad_counts": board_broad_counts,
        "large_broad_count": large_broad_count,
    }
