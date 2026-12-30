"""排名层读取预计算拆分事实的 SQLite 适配（只读事实表，不扫原始 ETF 表）。"""

from __future__ import annotations

import bisect
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

from pentad.finance.macro.data import store as macro_store
from pentad.finance.rankings.market_split_factor import (
    SPLIT_MARKET_WINDOW_DAYS,
    MarketSplitFactor,
)


def _factor_from_row(row: Mapping[str, Any]) -> MarketSplitFactor:
    return MarketSplitFactor(
        fact_date=str(row["trade_date"])[:10],
        split_etf_count_20d=int(row.get("split_etf_count_20d") or 0),
        split_event_count_20d=int(row.get("split_event_count_20d") or 0),
        split_ratio_sum_20d=float(row.get("split_ratio_sum_20d") or 0.0),
        split_ratio_max_20d=(
            None if row.get("split_ratio_max_20d") is None else float(row["split_ratio_max_20d"])
        ),
        window_days=SPLIT_MARKET_WINDOW_DAYS,
    )


def load_market_split_factor(
    conn: sqlite3.Connection, signal: str
) -> MarketSplitFactor | None:
    """读取严格早于 signal 的最近一条拆分事实（T-1 可用口径）。"""
    row = macro_store.latest_macro_split_fact_before(conn, signal)
    return _factor_from_row(row) if row else None


def load_market_split_series(
    conn: sqlite3.Connection, end: str
) -> list[MarketSplitFactor]:
    """读取 <= end 的全部日度拆分事实，供区间排名一次预加载。"""
    rows = macro_store.list_macro_split_facts(conn, end=end)
    return [_factor_from_row(row) for row in rows]


def align_market_split_factors(
    factors: Sequence[MarketSplitFactor], signal_days: Sequence[str]
) -> dict[str, MarketSplitFactor | None]:
    """按交易日对齐 T-1 最近事实：signal 日只取 fact_date < signal 的最后一行。"""
    dates = [item.fact_date for item in factors]
    out: dict[str, MarketSplitFactor | None] = {}
    for day in signal_days:
        pos = bisect.bisect_left(dates, str(day)[:10]) - 1
        out[day] = factors[pos] if pos >= 0 else None
    return out


__all__ = [
    "align_market_split_factors",
    "load_market_split_factor",
    "load_market_split_series",
]
