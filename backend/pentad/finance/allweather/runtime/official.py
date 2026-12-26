"""最近一条正式记录的只读视图，供今日数据卡片使用。

同一套读取逻辑覆盖全天候四表与伴生策略（纯进攻 / 纯防守 / 牛攻熊空）共享的 ``strategy_*`` 四表；
所有函数只读，不写任何表。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from pentad.finance.allweather.data.store import PEER_STRATEGIES
from pentad.finance.allweather.reasons import reason_text, warnings_from_note


@dataclass(frozen=True)
class _RecordTables:
    """一组日度策略四表的物理表名；peer 表额外带 strategy 过滤列。"""

    state: str
    position: str
    pnl: str
    trade: str
    has_strategy_column: bool = False


_ALLWEATHER_TABLES = _RecordTables(
    state="allweather_state_daily",
    position="allweather_position_daily",
    pnl="allweather_pnl_daily",
    trade="allweather_trade_ledger",
)
_PEER_TABLES = _RecordTables(
    state="strategy_state_daily",
    position="strategy_position_daily",
    pnl="strategy_pnl_daily",
    trade="strategy_trade_ledger",
    has_strategy_column=True,
)


def _validate_strategy(strategy: str) -> None:
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")


def _filter_clause(tables: _RecordTables, strategy: str | None) -> tuple[str, tuple[Any, ...]]:
    if tables.has_strategy_column:
        return " AND strategy=?", (strategy,)
    return "", ()


def _market_returns(conn: sqlite3.Connection, day: str) -> dict[str, float]:
    previous = conn.execute("SELECT MAX(date) FROM etf_daily WHERE date < ?", (day,)).fetchone()
    if previous is None or previous[0] is None:
        return {}
    prev_day = str(previous[0])[:10]
    rows = conn.execute(
        "SELECT date, code, close FROM etf_daily WHERE date IN (?, ?) AND close > 0",
        (day, prev_day),
    ).fetchall()
    prices: dict[str, dict[str, float]] = {day: {}, prev_day: {}}
    for item in rows:
        prices[str(item["date"])].setdefault(str(item["code"]), float(item["close"]))
    return {
        code: round(close / prices[prev_day][code] - 1.0, 8)
        for code, close in prices[day].items()
        if prices[prev_day].get(code)
    }


def _latest_state(
    conn: sqlite3.Connection,
    day: str | None,
    *,
    tables: _RecordTables,
    strategy: str | None = None,
) -> sqlite3.Row | None:
    filter_sql, filter_params = _filter_clause(tables, strategy)
    if day:
        return conn.execute(
            f"SELECT * FROM {tables.state} WHERE date <= ?{filter_sql} "
            "ORDER BY date DESC LIMIT 1",
            (day, *filter_params),
        ).fetchone()
    return conn.execute(
        f"SELECT * FROM {tables.state} WHERE 1=1{filter_sql} "
        "ORDER BY date DESC LIMIT 1",
        filter_params,
    ).fetchone()


def _latest_rebalance_state(
    conn: sqlite3.Connection,
    day: str | None,
    *,
    tables: _RecordTables,
    strategy: str | None = None,
) -> sqlite3.Row | None:
    filter_sql, filter_params = _filter_clause(tables, strategy)
    if day:
        return conn.execute(
            f"SELECT * FROM {tables.state} WHERE is_rebalance=1 AND date <= ?{filter_sql} "
            "ORDER BY date DESC LIMIT 1",
            (day, *filter_params),
        ).fetchone()
    return conn.execute(
        f"SELECT * FROM {tables.state} WHERE is_rebalance=1{filter_sql} "
        "ORDER BY date DESC LIMIT 1",
        filter_params,
    ).fetchone()


def _official_payload(
    conn: sqlite3.Connection,
    state: sqlite3.Row,
    *,
    tables: _RecordTables,
    strategy: str | None = None,
) -> dict[str, Any]:
    """把一行策略日度状态展开成今日页/记录页使用的正式记录。"""
    date = str(state["date"])[:10]
    filter_sql, filter_params = _filter_clause(tables, strategy)
    held_returns = {
        str(item["code"]): item["day_return"]
        for item in conn.execute(
            f"SELECT code, day_return FROM {tables.pnl} WHERE date=?{filter_sql}",
            (date, *filter_params),
        )
        if item["day_return"] is not None
    }
    market_returns = _market_returns(conn, date)

    def day_return(code: str) -> float | None:
        return held_returns.get(code, market_returns.get(code))

    pnl = [
        {
            "code": item["code"],
            "name": item["name"],
            "sleeve": item["sleeve"],
            "weight_start": item["weight_start"],
            "close_start": item["close_start"],
            "close_end": item["close_end"],
            "day_return": item["day_return"],
            "contribution": item["contribution"],
            "stale": bool(item["stale"]),
        }
        for item in conn.execute(
            f"SELECT code, name, sleeve, weight_start, close_start, close_end, "
            f" day_return, contribution, stale FROM {tables.pnl} "
            f"WHERE date=?{filter_sql} ORDER BY weight_start DESC, code",
            (date, *filter_params),
        )
    ]
    positions = [
        {
            "code": item["code"],
            "name": item["name"],
            "sleeve": item["sleeve"],
            "weight": item["weight"],
            "close": item["close"],
            "price_date": item["price_date"],
            "stale": bool(item["stale"]),
            "entry_date": item["entry_date"],
            "day_return": day_return(str(item["code"])),
        }
        for item in conn.execute(
            f"SELECT code, name, sleeve, weight, close, price_date, stale, entry_date "
            f"FROM {tables.position} WHERE date=?{filter_sql} ORDER BY weight DESC, code",
            (date, *filter_params),
        )
    ]
    trades = [
        {
            "seq": item["seq"],
            "code": item["code"],
            "name": item["name"],
            "action": item["action"],
            "prev_weight": item["prev_weight"],
            "target_weight": item["target_weight"],
            "delta_weight": item["delta_weight"],
            "price": item["price"],
            "price_date": item["price_date"],
            "stale": bool(item["stale"]),
            "reason": item["reason"],
            "reason_text": reason_text(str(item["reason"])),
            "day_return": day_return(str(item["code"])),
        }
        for item in conn.execute(
            f"SELECT seq, code, name, action, prev_weight, target_weight, delta_weight, "
            f" price, price_date, stale, reason FROM {tables.trade} "
            f"WHERE date=?{filter_sql} ORDER BY seq",
            (date, *filter_params),
        )
    ]
    extra_codes = []
    if any(row["stale"] for row in pnl) or any(row["stale"] for row in positions):
        extra_codes.append("prices_stale")
    if any(row["stale"] for row in trades):
        extra_codes.append("target_price_missing")
    reasons = str(state["reason"])
    return {
        "date": date,
        "state_before": state["state_before"],
        "state": state["state"],
        "regime": state["regime"],
        "reason": reasons,
        "reason_text": reason_text(reasons),
        "is_due": bool(state["is_due"]),
        "is_rebalance": bool(state["is_rebalance"]),
        "last_rebalance_date": state["last_rebalance_date"],
        "days_since_rebalance": state["days_since_rebalance"],
        "nav_start": state["nav_start"],
        "nav": state["nav"],
        "day_return": state["day_return"],
        "contribution_sum": state["contribution_sum"],
        "cash_weight_start": state["cash_weight_start"],
        "cash_weight": state["cash_weight"],
        "overlay_exposure_start": (
            state["overlay_exposure_start"] if "overlay_exposure_start" in state.keys() else None
        ),
        "overlay_exposure": (
            state["overlay_exposure"] if "overlay_exposure" in state.keys() else None
        ),
        "overlay_vol20": state["overlay_vol20"] if "overlay_vol20" in state.keys() else None,
        "theme_risk_multiplier": (
            state["theme_risk_multiplier"]
            if "theme_risk_multiplier" in state.keys()
            else None
        ),
        "split_consensus_active": (
            bool(state["split_consensus_active"])
            if "split_consensus_active" in state.keys()
            and state["split_consensus_active"] is not None
            else False
        ),
        "split_consensus_industries": (
            [
                item
                for item in str(state["split_consensus_industries"] or "").split(",")
                if item
            ]
            if "split_consensus_industries" in state.keys()
            else []
        ),
        "split_consensus_market_factor": (
            state["split_consensus_market_factor"]
            if "split_consensus_market_factor" in state.keys()
            else None
        ),
        "split_consensus_industry_factor": (
            state["split_consensus_industry_factor"]
            if "split_consensus_industry_factor" in state.keys()
            else None
        ),
        "positions_count": state["positions_count"],
        "turnover": state["turnover"],
        "data_status": state["data_status"],
        "data_note": state["data_note"],
        "created_at": state["created_at"],
        "warnings": warnings_from_note(state["data_note"], tuple(extra_codes)),
        "pnl": pnl,
        "positions": positions,
        "trades": trades,
    }


def latest_official(conn: sqlite3.Connection, day: str | None = None) -> dict[str, Any] | None:
    """只读返回截至 day（含）的最新一条正式记录（含持仓/收益/交易明细）。"""
    state = _latest_state(conn, day, tables=_ALLWEATHER_TABLES)
    if state is None:
        return None
    return _official_payload(conn, state, tables=_ALLWEATHER_TABLES)


def latest_rebalance(conn: sqlite3.Connection, day: str | None = None) -> dict[str, Any] | None:
    """只读返回截至 day（含）最近一次实际换仓日（is_rebalance=1）的正式记录。"""
    state = _latest_rebalance_state(conn, day, tables=_ALLWEATHER_TABLES)
    if state is None:
        return None
    return _official_payload(conn, state, tables=_ALLWEATHER_TABLES)


def latest_strategy_official(
    conn: sqlite3.Connection,
    strategy: str,
    day: str | None = None,
) -> dict[str, Any] | None:
    """只读返回截至 day（含）某伴生策略的最新正式记录，形状与全天候一致。"""
    _validate_strategy(strategy)
    state = _latest_state(
        conn,
        day,
        tables=_PEER_TABLES,
        strategy=strategy,
    )
    if state is None:
        return None
    return _official_payload(
        conn,
        state,
        tables=_PEER_TABLES,
        strategy=strategy,
    )


def latest_strategy_rebalance(
    conn: sqlite3.Connection,
    strategy: str,
    day: str | None = None,
) -> dict[str, Any] | None:
    """只读返回截至 day（含）某伴生策略最近一次实际换仓日的正式记录。"""
    _validate_strategy(strategy)
    state = _latest_rebalance_state(
        conn,
        day,
        tables=_PEER_TABLES,
        strategy=strategy,
    )
    if state is None:
        return None
    return _official_payload(
        conn,
        state,
        tables=_PEER_TABLES,
        strategy=strategy,
    )
