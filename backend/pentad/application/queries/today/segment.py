"""今日页区间统计 section：最近换仓日到最近交易日的只读表现。

同一套计算覆盖全天候与纯进攻伴生策略（读取对应状态表与 strategy 过滤）；
只读，不写任何表。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.today.common import _now, _today
from pentad.core.db import get_conn
from pentad.finance.allweather.data.store import ATTACK_CASH, PURE_ATTACK, PURE_DEFENSE


def _number(value: Any) -> float | None:
    return float(value) if value is not None else None


def _segment_for(
    conn: Any,
    today: str,
    strategy: str | None,
) -> dict[str, Any]:
    if strategy is None:
        state = conn.execute(
            "SELECT * FROM allweather_state_daily WHERE date <= ? ORDER BY date DESC LIMIT 1",
            (today,),
        ).fetchone()
    else:
        state = conn.execute(
            "SELECT * FROM strategy_state_daily WHERE strategy=? AND date <= ? "
            "ORDER BY date DESC LIMIT 1",
            (strategy, today),
        ).fetchone()
    if state is None:
        warning = (
            "没有已结算的全天候状态"
            if strategy is None
            else f"没有已结算的 {strategy} 策略状态"
        )
        return {
            "mode": "missing",
            "start_date": None,
            "end_date": None,
            "trading_days": 0,
            "latest_day_was_rebalance": False,
            "portfolio_return": None,
            "portfolio_nav_start": None,
            "portfolio_nav_end": None,
            "by_code": {},
            "warnings": [warning],
        }

    end = str(state["date"])[:10]
    is_rebalance = bool(state["is_rebalance"])
    if strategy is None:
        start_row = conn.execute(
            "SELECT MAX(date) FROM allweather_state_daily WHERE is_rebalance=1 AND date < ?",
            (end,),
        ).fetchone()
        start = str(start_row[0])[:10] if start_row and start_row[0] else None
        start_state = (
            conn.execute(
                "SELECT nav FROM allweather_state_daily WHERE date=?", (start,)
            ).fetchone()
            if start
            else None
        )
    else:
        start_row = conn.execute(
            "SELECT MAX(date) FROM strategy_state_daily "
            "WHERE strategy=? AND is_rebalance=1 AND date < ?",
            (strategy, end),
        ).fetchone()
        start = str(start_row[0])[:10] if start_row and start_row[0] else None
        start_state = (
            conn.execute(
                "SELECT nav FROM strategy_state_daily WHERE strategy=? AND date=?",
                (strategy, start),
            ).fetchone()
            if start
            else None
        )
    portfolio_return = (
        state["closed_segment_return"] if is_rebalance else state["segment_return"]
    )
    trading_days = 0
    by_code: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    if start:
        trading_days = int(
            conn.execute(
                "SELECT COUNT(*) FROM trade_calendar WHERE date > ? AND date <= ?",
                (start, end),
            ).fetchone()[0]
            or 0
        )
        rows = conn.execute(
            "SELECT s.code, s.close AS close_start, e.close AS close_end "
            "FROM etf_daily s JOIN etf_daily e ON e.code=s.code AND e.date=? "
            "WHERE s.date=? AND s.close > 0 AND e.close > 0",
            (end, start),
        ).fetchall()
        by_code = {
            str(row["code"]): {
                "close_start": float(row["close_start"]),
                "close_end": float(row["close_end"]),
                "return": round(float(row["close_end"]) / float(row["close_start"]) - 1, 6),
            }
            for row in rows
        }
    else:
        warnings.append("没有找到上一段调仓日")

    return {
        "mode": "closed" if is_rebalance and start else ("current" if start else "missing"),
        "start_date": start,
        "end_date": end,
        "trading_days": trading_days,
        "latest_day_was_rebalance": is_rebalance,
        "portfolio_return": _number(portfolio_return),
        "portfolio_nav_start": _number(start_state["nav"]) if start_state is not None else None,
        "portfolio_nav_end": _number(state["nav"]),
        "by_code": by_code,
        "warnings": warnings,
    }


def segment(now: datetime | None = None) -> dict[str, Any]:
    """最近调仓日 → 最近交易日的全天候区间统计（只读）。

    起点固定为 T 之前最近一次调仓日；T 本身是调仓日时，T 作为上一段终点，
    新段从 T 收盘开始（0 个交易日），不在这里显示为 0% 收益。
    """
    today = _today(_now(now))
    return _segment_for(get_conn(), today, None)


def pure_attack_segment(now: datetime | None = None) -> dict[str, Any]:
    """纯进攻策略最近换仓日 → 最近交易日的区间统计（只读，口径同全天候）。"""
    today = _today(_now(now))
    return _segment_for(get_conn(), today, PURE_ATTACK)


def pure_defense_segment(now: datetime | None = None) -> dict[str, Any]:
    """纯防守策略最近换仓日 → 最近交易日的区间统计（只读，口径同全天候）。"""
    today = _today(_now(now))
    return _segment_for(get_conn(), today, PURE_DEFENSE)


def attack_cash_segment(now: datetime | None = None) -> dict[str, Any]:
    """牛攻熊空策略最近换仓日 → 最近交易日的区间统计（只读，口径同全天候）。"""
    today = _today(_now(now))
    return _segment_for(get_conn(), today, ATTACK_CASH)
