"""全天候引擎的日度事实表：建表、单日写入、断点读取与区间清理。"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.finance.allweather.engine.models import DayResult

from .history_revision import _bump_history_revision, _historical_change
from .history_rows import _result_rows
from .history_schema import _STATE_HISTORY_COLUMNS, PEER_STRATEGIES


def save_results(conn: sqlite3.Connection, results: list[DayResult] | tuple[DayResult, ...], rule_version: str) -> None:
    """批量写入一段连续交易日的状态、持仓、PnL 和交易（单事务，逐行语义同 save_day）。"""
    if not results:
        return
    state_rows, position_rows, pnl_rows, trade_rows = _result_rows(results, rule_version)
    start, end = results[0].date, results[-1].date
    history_changed = _historical_change(conn, start, end, state_rows)
    with conn:
        for table in (
            "allweather_state_daily",
            "allweather_position_daily",
            "allweather_pnl_daily",
            "allweather_trade_ledger",
        ):
            conn.execute(f"DELETE FROM {table} WHERE date BETWEEN ? AND ?", (start, end))
        _write_states(conn, state_rows)
        conn.executemany(
            "INSERT INTO allweather_position_daily "
            "(date, code, name, sleeve, weight, close, price_date, stale, entry_date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            position_rows,
        )
        conn.executemany(
            "INSERT INTO allweather_pnl_daily "
            "(date, code, name, sleeve, weight_start, close_start, close_end, "
            " day_return, contribution, stale) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            pnl_rows,
        )
        conn.executemany(
            "INSERT INTO allweather_trade_ledger "
            "(date, seq, code, name, action, prev_weight, target_weight, delta_weight, "
            " price, price_date, stale, reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            trade_rows,
        )
        if history_changed:
            _bump_history_revision(conn)


def save_day(conn: sqlite3.Connection, result: DayResult, rule_version: str) -> None:
    """一个交易日的状态、收盘持仓、当日 PnL 和交易在同一个事务里替换。"""
    save_results(conn, [result], rule_version)


def _peer_historical_change(
    conn: sqlite3.Connection,
    strategy: str,
    start: str,
    end: str,
    state_rows: list[dict[str, Any]],
) -> bool:
    """伴生策略历史行是否被改写；与全天候共用历史版本号。"""
    latest_row = conn.execute("SELECT MAX(date) FROM strategy_state_daily WHERE strategy=?", (strategy,)).fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    if latest is None:
        return False
    start_day, end_day = str(start)[:10], min(str(end)[:10], latest)
    if start_day > end_day:
        return False
    old_rows = conn.execute(
        f"SELECT {', '.join(_STATE_HISTORY_COLUMNS)} FROM strategy_state_daily "
        "WHERE strategy=? AND date BETWEEN ? AND ? AND date < ? ORDER BY date",
        (strategy, start_day, end_day, latest),
    ).fetchall()
    new_rows = [
        row for row in state_rows if start_day <= str(row["date"])[:10] <= end_day and str(row["date"])[:10] < latest
    ]
    if not old_rows and not new_rows:
        return False
    if len(old_rows) != len(new_rows):
        return True
    old_by_date = {str(row[0])[:10]: tuple(row) for row in old_rows}
    for row in new_rows:
        date = str(row["date"])[:10]
        old = old_by_date.get(date)
        if old is None:
            return True
        if tuple(row[column] for column in _STATE_HISTORY_COLUMNS) != old:
            return True
    return False


def save_strategy_results(
    conn: sqlite3.Connection,
    strategy: str,
    results: list[DayResult] | tuple[DayResult, ...],
    rule_version: str,
) -> None:
    """批量写入伴生策略（纯进攻 / 纯防守 / 牛攻熊空）的日度状态、持仓、PnL 与交易。

    strategy 必须是 ``PEER_STRATEGIES`` 之一；与全天候表物理隔离，共用同一
    history_revision 以触发记录页缓存失效。单事务替换区间内该策略的旧行。
    """
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")
    if not results:
        return
    state_rows, position_rows, pnl_rows, trade_rows = _result_rows(results, rule_version)
    peer_state_rows = [{**row, "strategy": strategy} for row in state_rows]
    start, end = results[0].date, results[-1].date
    history_changed = _peer_historical_change(conn, strategy, start, end, peer_state_rows)
    with conn:
        _clear_peers(conn, strategy, start, end)
        _write_peers(conn, peer_state_rows)
        conn.executemany(
            "INSERT INTO strategy_position_daily "
            "(strategy, date, code, name, sleeve, weight, close, price_date, stale, entry_date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(strategy, *row) for row in position_rows],
        )
        conn.executemany(
            "INSERT INTO strategy_pnl_daily "
            "(strategy, date, code, name, sleeve, weight_start, close_start, close_end, "
            " day_return, contribution, stale) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(strategy, *row) for row in pnl_rows],
        )
        conn.executemany(
            "INSERT INTO strategy_trade_ledger "
            "(strategy, date, seq, code, name, action, prev_weight, target_weight, delta_weight, "
            " price, price_date, stale, reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(strategy, *row) for row in trade_rows],
        )
        if history_changed:
            _bump_history_revision(conn)


def _write_peers(conn: sqlite3.Connection, peer_state_rows: list[dict]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO strategy_state_daily "
        "(strategy, date, state_before, state, regime, is_due, is_rebalance, reason, "
        " last_rebalance_date, days_since_rebalance, nav_start, nav, day_return, "
        " contribution_sum, cash_weight_start, cash_weight, overlay_exposure_start, "
        " overlay_exposure, overlay_vol20, theme_risk_multiplier, "
        " split_consensus_active, split_consensus_industries, "
        " split_consensus_market_factor, split_consensus_industry_factor, "
        " positions_count, turnover, "
        " segment_start_date, segment_start_nav, segment_return, closed_segment_return, "
        " macro_date, breadth60, breadth_threshold, up_ratio_ma10, hs300_close, hs300_ma250, "
        " hs300_below_ma250, risk_condition, data_status, data_note, rule_version, "
        " qfq_revision, created_at) "
        "VALUES (:strategy, :date, :state_before, :state, :regime, :is_due, :is_rebalance, :reason, "
        " :last_rebalance_date, :days_since_rebalance, :nav_start, :nav, :day_return, "
        " :contribution_sum, :cash_weight_start, :cash_weight, :overlay_exposure_start, "
        " :overlay_exposure, :overlay_vol20, :theme_risk_multiplier, "
        " :split_consensus_active, :split_consensus_industries, "
        " :split_consensus_market_factor, :split_consensus_industry_factor, "
        " :positions_count, :turnover, "
        " :segment_start_date, :segment_start_nav, :segment_return, :closed_segment_return, "
        " :macro_date, :breadth60, :breadth_threshold, :up_ratio_ma10, :hs300_close, :hs300_ma250, "
        " :hs300_below_ma250, :risk_condition, :data_status, :data_note, :rule_version, "
        " :qfq_revision, :created_at)",
        peer_state_rows,
    )


def _clear_peers(conn: sqlite3.Connection, strategy: str, start: str, end: str) -> None:
    for table in (
        "strategy_state_daily",
        "strategy_position_daily",
        "strategy_pnl_daily",
        "strategy_trade_ledger",
    ):
        conn.execute(
            f"DELETE FROM {table} WHERE strategy=? AND date BETWEEN ? AND ?",
            (strategy, start, end),
        )


def _write_states(conn: sqlite3.Connection, state_rows: list[dict]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO allweather_state_daily "
        "(date, state_before, state, regime, is_due, is_rebalance, reason, "
        " last_rebalance_date, days_since_rebalance, nav_start, nav, day_return, "
        " contribution_sum, cash_weight_start, cash_weight, overlay_exposure_start, "
        " overlay_exposure, overlay_vol20, theme_risk_multiplier, "
        " split_consensus_active, split_consensus_industries, "
        " split_consensus_market_factor, split_consensus_industry_factor, "
        " positions_count, turnover, "
        " segment_start_date, segment_start_nav, segment_return, closed_segment_return, "
        " macro_date, breadth60, breadth_threshold, up_ratio_ma10, hs300_close, hs300_ma250, "
        " hs300_below_ma250, risk_condition, data_status, data_note, rule_version, "
        " qfq_revision, created_at) "
        "VALUES (:date, :state_before, :state, :regime, :is_due, :is_rebalance, :reason, "
        " :last_rebalance_date, :days_since_rebalance, :nav_start, :nav, :day_return, "
        " :contribution_sum, :cash_weight_start, :cash_weight, :overlay_exposure_start, "
        " :overlay_exposure, :overlay_vol20, :theme_risk_multiplier, "
        " :split_consensus_active, :split_consensus_industries, "
        " :split_consensus_market_factor, :split_consensus_industry_factor, "
        " :positions_count, :turnover, "
        " :segment_start_date, :segment_start_nav, :segment_return, :closed_segment_return, "
        " :macro_date, :breadth60, :breadth_threshold, :up_ratio_ma10, :hs300_close, :hs300_ma250, "
        " :hs300_below_ma250, :risk_condition, :data_status, :data_note, :rule_version, "
        " :qfq_revision, :created_at)",
        state_rows,
    )
