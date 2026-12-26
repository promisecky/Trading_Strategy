"""全天候引擎的日度事实表：建表、单日写入、断点读取与区间清理。"""

from __future__ import annotations

from typing import Any

from pentad.finance.allweather.engine.models import DayResult

from .history_revision import _stamp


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
            ",".join(result.split_consensus_industries) if result.split_consensus_industries else ""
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
        trade_rows.extend(_trades(result))
    return state_rows, position_rows, pnl_rows, trade_rows


def _trades(result: DayResult) -> list[tuple[Any, ...]]:
    trade_rows: list[tuple[Any, ...]] = []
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
    return trade_rows
