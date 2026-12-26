"""全天候今日预估输出组装：把 DayResult 加工成强类型 PreviewResult。

这一层不参与引擎决策，只负责展示所需派生字段：
- 持仓/交易的当日收益率补全（用昨日收盘）；
- PnL 排序与类型化；
- 行情时点/模式、数据质量警告、跳过代码、排名来源等元数据；
- 最终由 `PreviewResult.to_dict()` 输出与旧版一致的 JSON payload。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.engine.models import DayResult, Holding, Quote
from pentad.finance.allweather.reasons import reason_text, warnings_from_note
from pentad.finance.allweather.runtime.preview.models import (
    PreviewInput,
    PreviewMarketInput,
    PreviewPnlRow,
    PreviewPosition,
    PreviewResult,
    PreviewSkipped,
    PreviewTrade,
    PreviewWarning,
)


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def build_preview_payload(
    conn: sqlite3.Connection,
    prepared: PreviewInput,
    result: DayResult,
) -> PreviewResult:
    """主方法：计算展示派生字段并把 DayResult 序列化成 PreviewResult。"""
    facts = prepared.facts
    day = facts.date
    market = prepared.market
    quotes = dict(facts.quotes)
    held_returns = {row.code: row.day_return for row in result.pnl}
    return_codes = {
        row.code for row in result.positions
    } | {row.code for row in result.trades}
    previous_closes = _previous_closes(conn, day, return_codes)

    ranking_dates = prepared.ranking_dates
    ranking_carried = bool(ranking_dates) and ranking_dates != {day}
    ranking_source = (
        "intraday"
        if prepared.ranking_live
        else ("carried" if ranking_carried else "settled")
    )
    note = _build_note(result, ranking_carried, ranking_dates)
    pnl = _pnl_rows(result)
    all_codes = (
        {row.code for row in pnl}
        | {row.code for row in result.positions}
        | {row.code for row in result.trades}
    )
    quote_as_of, price_mode = _price_meta(quotes, all_codes, day, market)
    warnings = _build_warnings(result, pnl, quotes, all_codes, note)
    skipped = tuple(
        PreviewSkipped(code=code, name=facts.names.get(code))
        for code in result.skipped
    )
    positions = _position_rows(
        result, held_returns, quotes, previous_closes, day
    )
    held_positions, held_cash_weight = _held_position_rows(
        prepared.state.holdings,
        prepared.state.cash_weight,
        result,
        quotes,
        day,
    )
    trades = _trade_rows(result, held_returns, quotes, previous_closes)

    return PreviewResult(
        status=result.data_status if result.data_status in {"blocked", "degraded"} else "ok",
        engine_rule_version=ALLWEATHER_RULE_VERSION,
        date=result.date,
        previous_state_date=prepared.state.date,
        facts_mode="preview",
        macro_source=prepared.macro_source,
        ranking_source=ranking_source,
        ranking_date=max(ranking_dates) if ranking_dates else None,
        state_before=result.state_before,
        state=result.state,
        regime=result.regime,
        macro_risk_condition=(
            None if facts.macro is None else bool(facts.macro.risk_condition)
        ),
        split_trigger=bool(facts.split_trigger),
        split_hit_codes=tuple(
            sorted(h.code for h in prepared.state.holdings if h.code in facts.split_penalized_codes)
        ),
        is_due=result.is_due,
        days_since_rebalance=result.days_since_rebalance,
        is_rebalance=result.is_rebalance,
        reason=result.reason,
        reason_text=reason_text(result.reason),
        nav_start=result.nav_start,
        nav=result.nav,
        day_return=result.day_return,
        contribution_sum=result.contribution_sum,
        cash_weight_start=result.cash_weight_start,
        cash_weight=result.cash_weight,
        overlay_exposure_start=result.overlay_exposure_start,
        overlay_exposure=result.overlay_exposure,
        overlay_vol20=result.overlay_vol20,
        theme_risk_multiplier=result.theme_risk_multiplier,
        split_consensus_active=result.split_consensus_active,
        split_consensus_industries=result.split_consensus_industries,
        split_consensus_market_factor=result.split_consensus_market_factor,
        split_consensus_industry_factor=result.split_consensus_industry_factor,
        turnover=result.turnover,
        last_rebalance_date=result.last_rebalance_date,
        last_rebalance_date_start=prepared.state.last_rebalance_date,
        trade_count=len(result.trades),
        data_status=result.data_status,
        data_note=note,
        warnings=warnings,
        skipped=skipped,
        quote_as_of=quote_as_of,
        price_mode=price_mode,
        pnl=pnl,
        positions=positions,
        held_positions=held_positions,
        held_cash_weight=held_cash_weight,
        trades=trades,
        generated_at=_stamp(),
    )


def blocked_result(
    status: str,
    day: str,
    *,
    previous_day: str | None = None,
    state_date: str | None = None,
) -> PreviewResult:
    """无法执行 step_day（日历缺失/断点缺失）时返回的统一 blocked 结果。"""
    return PreviewResult(
        status=status,
        engine_rule_version=None,
        date=day,
        previous_state_date=previous_day,
        facts_mode="preview",
        macro_source="missing",
        ranking_source="missing",
        ranking_date=None,
        state_before=None,
        state=None,
        regime=None,
        is_due=None,
        days_since_rebalance=None,
        is_rebalance=False,
        reason=status,
        reason_text=reason_text(status),
        nav_start=None,
        nav=None,
        day_return=None,
        contribution_sum=0.0,
        cash_weight_start=None,
        cash_weight=None,
        overlay_exposure_start=None,
        overlay_exposure=None,
        overlay_vol20=None,
        theme_risk_multiplier=None,
        turnover=0.0,
        last_rebalance_date=None,
        last_rebalance_date_start=None,
        trade_count=0,
        data_status="blocked",
        data_note="",
        warnings=(),
        skipped=(),
        quote_as_of=None,
        price_mode="carried_close",
        pnl=(),
        positions=(),
        held_positions=(),
        held_cash_weight=None,
        trades=(),
        generated_at=_stamp(),
        previous_day=previous_day,
        state_date=state_date,
        is_blocked=True,
    )


def _build_note(
    result: DayResult,
    ranking_carried: bool,
    ranking_dates: frozenset[str],
) -> str:
    note = result.data_note
    if ranking_carried:
        note = ",".join(
            part
            for part in (note, f"ranking_carried:{max(ranking_dates)}")
            if part
        )
    return note


def _build_warnings(
    result: DayResult,
    pnl: tuple[PreviewPnlRow, ...],
    quotes: dict[str, Quote],
    all_codes: set[str],
    note: str,
) -> tuple[PreviewWarning, ...]:
    stale_rows = any(row.stale for row in pnl) or any(
        quote.stale for code, quote in quotes.items() if code in all_codes
    )
    extra_codes: list[str] = []
    if stale_rows:
        extra_codes.append("prices_stale")
    if result.skipped:
        extra_codes.append("target_price_missing")
    items = warnings_from_note(note, tuple(extra_codes))
    return tuple(
        PreviewWarning(code=str(item["code"]), text=str(item["text"]))
        for item in items
    )


def _position_rows(
    result: DayResult,
    held_returns: dict[str, float],
    quotes: dict[str, Quote],
    previous_closes: dict[str, float],
    day: str,
) -> tuple[PreviewPosition, ...]:
    return tuple(
        PreviewPosition(
            code=holding.code,
            name=holding.name,
            weight=holding.weight,
            close=holding.close,
            price_date=holding.price_date,
            entry_date=holding.entry_date,
            day_return=_position_return(
                holding.code, held_returns, quotes, previous_closes
            ),
            stale=holding.price_date != day,
            sleeve=result.state,
        )
        for holding in result.positions
    )


def _held_position_rows(
    previous_holdings: tuple[Holding, ...],
    previous_cash_weight: float,
    result: DayResult,
    quotes: dict[str, Quote],
    day: str,
) -> tuple[tuple[PreviewPosition, ...], float | None]:
    """当前实际持仓盯市：换仓前上一正式日持仓 + 今日盘中价，权重按当日收益漂移。

    与 `positions` 的区别：换仓日 `positions` 是收盘模拟目标，`held_positions` 始终是
    此刻真实持有的标的；现金权重同样取换仓前现金盯市值，而不是目标现金。
    """
    previous_by_code = {holding.code: holding for holding in previous_holdings}
    raw_day_return = sum(float(row.contribution) for row in result.pnl)
    denominator = 1.0 + raw_day_return
    rows: list[PreviewPosition] = []
    for row in result.pnl:
        previous = previous_by_code.get(row.code)
        quote = quotes.get(row.code)
        weight = (
            float(row.weight_start) * (1.0 + float(row.day_return)) / denominator
            if denominator > 0
            else float(row.weight_start)
        )
        price_date = (
            quote.price_date
            if quote is not None and quote.price_date
            else (previous.price_date if previous is not None else None)
        )
        rows.append(
            PreviewPosition(
                code=row.code,
                name=row.name or (previous.name if previous is not None else None),
                weight=round(weight, 8),
                close=row.close_end,
                price_date=price_date,
                entry_date=previous.entry_date if previous is not None else None,
                day_return=row.day_return,
                stale=bool(row.stale),
                sleeve=row.sleeve or result.state_before,
            )
        )
    cash = (
        round(float(previous_cash_weight) / denominator, 8)
        if denominator > 0
        else round(float(previous_cash_weight), 8)
    )
    return tuple(rows), cash


def _trade_rows(
    result: DayResult,
    held_returns: dict[str, float],
    quotes: dict[str, Quote],
    previous_closes: dict[str, float],
) -> tuple[PreviewTrade, ...]:
    return tuple(
        PreviewTrade(
            seq=trade.seq,
            code=trade.code,
            name=trade.name,
            action=trade.action,
            prev_weight=trade.prev_weight,
            target_weight=trade.target_weight,
            delta_weight=trade.delta_weight,
            price=trade.price,
            price_date=trade.price_date,
            stale=bool(trade.stale),
            reason=trade.reason,
            reason_text=reason_text(trade.reason),
            day_return=_position_return(
                trade.code, held_returns, quotes, previous_closes
            ),
        )
        for trade in result.trades
    )


def _previous_closes(
    conn: sqlite3.Connection,
    day: str,
    codes: set[str],
) -> dict[str, float]:
    if not codes:
        return {}
    previous = conn.execute(
        "SELECT MAX(date) FROM etf_daily WHERE date < ?", (day,)
    ).fetchone()
    if previous is None or previous[0] is None:
        return {}
    ordered = sorted(codes)
    placeholders = ",".join("?" for _ in ordered)
    rows = conn.execute(
        f"SELECT code, close FROM etf_daily WHERE date=? AND code IN ({placeholders})",
        (str(previous[0])[:10], *ordered),
    ).fetchall()
    return {str(row["code"]): float(row["close"]) for row in rows if row["close"]}


def _position_return(
    code: str,
    held_returns: dict[str, float],
    quotes: dict[str, Quote],
    previous: dict[str, float],
) -> float | None:
    if code in held_returns:
        return held_returns[code]
    quote = quotes.get(code)
    before = previous.get(code)
    if quote is not None and quote.prev_close is not None and quote.prev_close > 0:
        before = quote.prev_close
    if quote is None or quote.close is None or quote.stale or not before:
        return None
    return round(float(quote.close) / before - 1.0, 8)


def _price_meta(
    quotes: dict[str, Quote],
    codes: set[str],
    day: str,
    market: PreviewMarketInput,
) -> tuple[str | None, str]:
    selected = [quotes[code] for code in codes if code in quotes]
    same_day = [
        quote
        for quote in selected
        if quote.close is not None and quote.price_date == day and not quote.stale
    ]
    stale = [
        quote
        for quote in selected
        if quote.close is None or quote.price_date != day or quote.stale
    ]
    if selected and len(same_day) == len(selected):
        mode = "intraday" if market.live else "close"
    elif same_day:
        mode = "mixed"
    else:
        mode = "carried_close"
    quote_as_of = market.quote_as_of if mode == "intraday" else None
    if quote_as_of is None:
        dates = [str(quote.price_date)[:10] for quote in selected if quote.price_date]
        quote_as_of = max(dates) if dates else (day if same_day else None)
    if stale and mode in {"intraday", "close", "mixed"}:
        mode = "mixed" if mode != "carried_close" else mode
    return quote_as_of, mode


def _pnl_rows(result: DayResult) -> tuple[PreviewPnlRow, ...]:
    rows = sorted(result.pnl, key=lambda row: (-row.weight_start, row.code))
    return tuple(
        PreviewPnlRow(
            code=row.code,
            name=row.name,
            sleeve=row.sleeve,
            weight_start=row.weight_start,
            close_start=row.close_start,
            close_end=row.close_end,
            day_return=row.day_return,
            contribution=row.contribution,
            stale=bool(row.stale),
        )
        for row in rows
    )
