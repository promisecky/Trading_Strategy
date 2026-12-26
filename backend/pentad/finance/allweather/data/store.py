"""全天候引擎的日度事实表：建表、单日写入、断点读取与区间清理。"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.finance.allweather.engine.models import EngineState, Holding

from .history_revision import _bump_history_revision, history_revision
from .history_schema import (
    ATTACK_CASH,
    HISTORY_REVISION_KEY,
    PEER_SCHEMA,
    PEER_STRATEGIES,
    PURE_ATTACK,
    PURE_DEFENSE,
    SCHEMA,
    _ensure_state_columns,
)
from .history_writes import save_day, save_results, save_strategy_results


def latest_strategy_date(conn: sqlite3.Connection, strategy: str) -> str | None:
    """伴生策略最后一条日度状态日期。"""
    row = conn.execute("SELECT MAX(date) FROM strategy_state_daily WHERE strategy=?", (strategy,)).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def load_strategy_checkpoint(conn: sqlite3.Connection, strategy: str, before_date: str) -> EngineState | None:
    """读取伴生策略在 before_date 之前最后一个日度断点。"""
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")
    row = conn.execute(
        "SELECT * FROM strategy_state_daily WHERE strategy=? AND date < ? ORDER BY date DESC LIMIT 1",
        (strategy, before_date),
    ).fetchone()
    if row is None:
        return None
    positions = conn.execute(
        "SELECT code, name, weight, close, price_date, entry_date "
        "FROM strategy_position_daily WHERE strategy=? AND date=? ORDER BY code",
        (strategy, row["date"]),
    ).fetchall()
    holdings = tuple(
        Holding(
            code=str(item["code"]),
            name=item["name"],
            weight=float(item["weight"]),
            close=item["close"],
            price_date=item["price_date"],
            entry_date=item["entry_date"],
        )
        for item in positions
    )
    return EngineState(
        date=str(row["date"]),
        state=str(row["state"]),
        holdings=holdings,
        cash_weight=float(row["cash_weight"] or 0.0),
        nav=float(row["nav"]),
        last_rebalance_date=row["last_rebalance_date"],
        segment_start_date=row["segment_start_date"],
        segment_start_nav=float(row["segment_start_nav"] or row["nav"]),
        overlay_exposure=(float(row["overlay_exposure"]) if dict(row).get("overlay_exposure") is not None else 1.0),
    )


def delete_strategy_range(conn: sqlite3.Connection, strategy: str, start: str, end: str) -> None:
    """删除某伴生策略区间日度行；改写已有历史时递增共享历史版本。"""
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")
    latest_row = conn.execute("SELECT MAX(date) FROM strategy_state_daily WHERE strategy=?", (strategy,)).fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    touches_history = bool(
        latest
        and str(start)[:10] < latest
        and conn.execute(
            "SELECT 1 FROM strategy_state_daily WHERE strategy=? AND date BETWEEN ? AND ? AND date < ? LIMIT 1",
            (strategy, str(start)[:10], str(end)[:10], latest),
        ).fetchone()
    )
    with conn:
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
        if touches_history:
            _bump_history_revision(conn)


def load_checkpoint(conn: sqlite3.Connection, before_date: str) -> EngineState | None:
    """读取 before_date 之前最后一个日度状态；用于增量续跑和中途重建。"""
    row = conn.execute(
        "SELECT * FROM allweather_state_daily WHERE date < ? ORDER BY date DESC LIMIT 1",
        (before_date,),
    ).fetchone()
    if row is None:
        return None
    positions = conn.execute(
        "SELECT code, name, weight, close, price_date, entry_date "
        "FROM allweather_position_daily WHERE date=? ORDER BY code",
        (row["date"],),
    ).fetchall()
    holdings = tuple(
        Holding(
            code=str(item["code"]),
            name=item["name"],
            weight=float(item["weight"]),
            close=item["close"],
            price_date=item["price_date"],
            entry_date=item["entry_date"],
        )
        for item in positions
    )
    return EngineState(
        date=str(row["date"]),
        state=str(row["state"]),
        holdings=holdings,
        cash_weight=float(row["cash_weight"] or 0.0),
        nav=float(row["nav"]),
        last_rebalance_date=row["last_rebalance_date"],
        segment_start_date=row["segment_start_date"],
        segment_start_nav=float(row["segment_start_nav"] or row["nav"]),
        overlay_exposure=(float(row["overlay_exposure"]) if dict(row).get("overlay_exposure") is not None else 1.0),
    )


def delete_range(conn: sqlite3.Connection, start: str, end: str) -> None:
    latest_row = conn.execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    touches_history = bool(
        latest
        and str(start)[:10] < latest
        and conn.execute(
            "SELECT 1 FROM allweather_state_daily WHERE date BETWEEN ? AND ? AND date < ? LIMIT 1",
            (str(start)[:10], str(end)[:10], latest),
        ).fetchone()
    )
    with conn:
        for table in (
            "allweather_state_daily",
            "allweather_position_daily",
            "allweather_pnl_daily",
            "allweather_trade_ledger",
        ):
            conn.execute(f"DELETE FROM {table} WHERE date BETWEEN ? AND ?", (start, end))
        if touches_history:
            _bump_history_revision(conn)


def latest_date(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()
    return str(row[0])[:10] if row and row[0] else None


def latest_fact_date(conn: sqlite3.Connection) -> str | None:
    """宏观、进攻/防御排名、行情四类事实都存在时的最近共同日期。"""
    for table in ("fact_macro_daily", "ranking_run", "etf_daily"):
        if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is None:
            return None
    for strategy in ("attack", "defense"):
        if conn.execute("SELECT 1 FROM ranking_run WHERE strategy=? LIMIT 1", (strategy,)).fetchone() is None:
            return None
    row = conn.execute(
        "SELECT MIN(m) FROM ("
        " SELECT MAX(signal_date) m FROM fact_macro_daily"
        " UNION ALL SELECT MAX(signal_date) FROM ranking_run"
        " WHERE strategy='attack' AND status IN ('ok','empty')"
        " UNION ALL SELECT MAX(signal_date) FROM ranking_run"
        " WHERE strategy='defense' AND status IN ('ok','empty')"
        " UNION ALL SELECT MAX(date) FROM etf_daily"
        ")"
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def summary(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        "SELECT COUNT(*), MIN(date), MAX(date), SUM(is_rebalance) FROM allweather_state_daily"
    ).fetchone()
    states = {
        str(item[0]): int(item[1])
        for item in conn.execute("SELECT state, COUNT(*) FROM allweather_state_daily GROUP BY state")
    }
    return {
        "days": int(row[0] or 0),
        "start": row[1],
        "end": row[2],
        "rebalances": int(row[3] or 0),
        "states": states,
    }


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.executescript(PEER_SCHEMA)
    _ensure_state_columns(conn, "allweather_state_daily")
    _ensure_state_columns(conn, "strategy_state_daily")
    if history_revision(conn) is None:
        with conn:
            _bump_history_revision(conn)


__all__ = [
    "ATTACK_CASH",
    "HISTORY_REVISION_KEY",
    "PEER_SCHEMA",
    "PEER_STRATEGIES",
    "PURE_ATTACK",
    "PURE_DEFENSE",
    "SCHEMA",
    "delete_range",
    "delete_strategy_range",
    "ensure_schema",
    "history_revision",
    "latest_date",
    "latest_fact_date",
    "latest_strategy_date",
    "load_checkpoint",
    "load_strategy_checkpoint",
    "save_day",
    "save_results",
    "save_strategy_results",
    "summary",
]
