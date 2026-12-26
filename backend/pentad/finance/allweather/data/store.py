"""全天候引擎的日度事实表：建表、单日写入、断点读取与区间清理。"""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime
from typing import Any

from pentad.finance.allweather.engine.models import DayResult, EngineState, Holding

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


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.executescript(PEER_SCHEMA)
    _ensure_state_columns(conn, "allweather_state_daily")
    _ensure_state_columns(conn, "strategy_state_daily")
    if history_revision(conn) is None:
        with conn:
            _bump_history_revision(conn)


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def history_revision(conn: sqlite3.Connection) -> str | None:
    """读取全天候历史结果版本；历史行被重写后递增，正常追加新交易日不变。"""
    try:
        row = conn.execute(
            "SELECT value FROM app_meta WHERE key=?", (HISTORY_REVISION_KEY,)
        ).fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row and row[0] is not None else None


def _bump_history_revision(conn: sqlite3.Connection) -> str | None:
    value = str(time.time_ns())
    try:
        conn.execute(
            "INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (HISTORY_REVISION_KEY, value, _stamp()),
        )
    except sqlite3.Error:
        return None
    return value


def _historical_change(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    state_rows: list[dict[str, Any]],
) -> bool:
    """判断本次写入是否改写了“已有最新日之前”的历史状态行。

    最新交易日内的修订由记录页增量窗口刷新覆盖，不触发全量缓存失效；
    只有历史日期被改写、删除或在历史区间补入新行时才需要递增历史版本。
    """
    latest_row = conn.execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    if latest is None:
        return False
    start_day, end_day = str(start)[:10], min(str(end)[:10], latest)
    if start_day > end_day:
        return False
    old_rows = conn.execute(
        f"SELECT {', '.join(_STATE_HISTORY_COLUMNS)} FROM allweather_state_daily "
        "WHERE date BETWEEN ? AND ? AND date < ? ORDER BY date",
        (start_day, end_day, latest),
    ).fetchall()
    new_rows = [
        row
        for row in state_rows
        if start_day <= str(row["date"])[:10] <= end_day and str(row["date"])[:10] < latest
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


def _round(value: float | None, digits: int = 8) -> float | None:
    return None if value is None else round(float(value), digits)


def _bool_int(value: bool | None) -> int | None:
    return None if value is None else (1 if value else 0)


def _state_row(result: DayResult) -> dict[str, Any]:
    macro = result.macro
    return {
        "date": result.date,
        "state_before": result.state_before,
        "state": result.state,
        "regime": result.regime,
        "is_due": 1 if result.is_due else 0,
        "is_rebalance": 1 if result.is_rebalance else 0,
        "reason": result.reason,
        "last_rebalance_date": result.last_rebalance_date,
        "days_since_rebalance": result.days_since_rebalance,
        "nav_start": _round(result.nav_start),
        "nav": _round(result.nav),
        "day_return": _round(result.day_return),
        "contribution_sum": _round(result.contribution_sum),
        "cash_weight_start": _round(result.cash_weight_start),
        "cash_weight": _round(result.cash_weight),
        "overlay_exposure_start": _round(result.overlay_exposure_start),
        "overlay_exposure": _round(result.overlay_exposure),
        "overlay_vol20": _round(result.overlay_vol20),
        "theme_risk_multiplier": _round(result.theme_risk_multiplier),
        "split_consensus_active": 1 if result.split_consensus_active else 0,
        "split_consensus_industries": (
            ",".join(result.split_consensus_industries)
            if result.split_consensus_industries
            else ""
        ),
        "split_consensus_market_factor": _round(result.split_consensus_market_factor),
        "split_consensus_industry_factor": _round(result.split_consensus_industry_factor),
        "positions_count": len(result.positions),
        "turnover": _round(result.turnover),
        "segment_start_date": result.segment_start_date,
        "segment_start_nav": _round(result.segment_start_nav),
        "segment_return": _round(result.segment_return),
        "closed_segment_return": _round(result.closed_segment_return),
        "macro_date": macro.date if macro is not None else None,
        "breadth60": _round(macro.breadth60 if macro is not None else None),
        "breadth_threshold": _round(macro.breadth_threshold if macro is not None else None),
        "up_ratio_ma10": _round(macro.up_ratio_ma10 if macro is not None else None),
        "hs300_close": _round(macro.hs300_close if macro is not None else None),
        "hs300_ma250": _round(macro.hs300_ma250 if macro is not None else None),
        "hs300_below_ma250": _bool_int(macro.hs300_below_ma250 if macro is not None else None),
        "risk_condition": _bool_int(macro.risk_condition if macro is not None else None),
        "data_status": result.data_status,
        "data_note": result.data_note,
        "rule_version": "",  # save_day fills the engine rule version
        "qfq_revision": result.qfq_revision,
        "created_at": _stamp(),
    }


def _result_rows(
    results: list[DayResult] | tuple[DayResult, ...], rule_version: str
) -> tuple[
    list[dict[str, Any]],
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
    list[tuple[Any, ...]],
]:
    """把 DayResult 序列转成四张表待写入行；allweather 与 peer 共用。"""
    state_rows: list[dict[str, Any]] = []
    position_rows: list[tuple[Any, ...]] = []
    pnl_rows: list[tuple[Any, ...]] = []
    trade_rows: list[tuple[Any, ...]] = []
    for result in results:
        state = _state_row(result)
        state["rule_version"] = rule_version
        state_rows.append(state)
        position_rows.extend(
            (
                result.date,
                holding.code,
                holding.name,
                result.state,
                _round(holding.weight),
                _round(holding.close),
                holding.price_date,
                1 if holding.price_date != result.date else 0,
                holding.entry_date,
            )
            for holding in result.positions
        )
        pnl_rows.extend(
            (
                result.date,
                row.code,
                row.name,
                row.sleeve,
                _round(row.weight_start),
                _round(row.close_start),
                _round(row.close_end),
                _round(row.day_return),
                _round(row.contribution),
                1 if row.stale else 0,
            )
            for row in result.pnl
        )
        trade_rows.extend(
            (
                trade.date,
                trade.seq,
                trade.code,
                trade.name,
                trade.action,
                _round(trade.prev_weight),
                _round(trade.target_weight),
                _round(trade.delta_weight),
                _round(trade.price),
                trade.price_date,
                1 if trade.stale else 0,
                trade.reason,
            )
            for trade in result.trades
        )
    return state_rows, position_rows, pnl_rows, trade_rows


def save_results(
    conn: sqlite3.Connection, results: list[DayResult] | tuple[DayResult, ...], rule_version: str
) -> None:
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
    latest_row = conn.execute(
        "SELECT MAX(date) FROM strategy_state_daily WHERE strategy=?", (strategy,)
    ).fetchone()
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
        row
        for row in state_rows
        if start_day <= str(row["date"])[:10] <= end_day and str(row["date"])[:10] < latest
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


def latest_strategy_date(conn: sqlite3.Connection, strategy: str) -> str | None:
    """伴生策略最后一条日度状态日期。"""
    row = conn.execute(
        "SELECT MAX(date) FROM strategy_state_daily WHERE strategy=?", (strategy,)
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def load_strategy_checkpoint(
    conn: sqlite3.Connection, strategy: str, before_date: str
) -> EngineState | None:
    """读取伴生策略在 before_date 之前最后一个日度断点。"""
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")
    row = conn.execute(
        "SELECT * FROM strategy_state_daily WHERE strategy=? AND date < ? "
        "ORDER BY date DESC LIMIT 1",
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
        overlay_exposure=(
            float(row["overlay_exposure"])
            if "overlay_exposure" in row.keys() and row["overlay_exposure"] is not None
            else 1.0
        ),
    )


def delete_strategy_range(
    conn: sqlite3.Connection, strategy: str, start: str, end: str
) -> None:
    """删除某伴生策略区间日度行；改写已有历史时递增共享历史版本。"""
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")
    latest_row = conn.execute(
        "SELECT MAX(date) FROM strategy_state_daily WHERE strategy=?", (strategy,)
    ).fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    touches_history = bool(
        latest
        and str(start)[:10] < latest
        and conn.execute(
            "SELECT 1 FROM strategy_state_daily WHERE strategy=? AND date BETWEEN ? AND ? "
            "AND date < ? LIMIT 1",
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
        overlay_exposure=(
            float(row["overlay_exposure"])
            if "overlay_exposure" in row.keys() and row["overlay_exposure"] is not None
            else 1.0
        ),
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
        if conn.execute(
            "SELECT 1 FROM ranking_run WHERE strategy=? LIMIT 1", (strategy,)
        ).fetchone() is None:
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
        for item in conn.execute(
            "SELECT state, COUNT(*) FROM allweather_state_daily GROUP BY state"
        )
    }
    return {
        "days": int(row[0] or 0),
        "start": row[1],
        "end": row[2],
        "rebalances": int(row[3] or 0),
        "states": states,
    }
