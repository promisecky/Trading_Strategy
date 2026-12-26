"""收盘盯市与持仓漂移估值（纯函数）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pentad.finance.allweather.engine.models import Holding, MarkResult, PnlRow, Quote

EPS = 1e-8


def _quote_close(quote: Quote | None, fallback: float | None) -> tuple[float | None, str | None, bool]:
    """返回 (估值收盘, 价格日期, 是否不是当日行情)。"""
    if quote is not None and quote.close is not None:
        return quote.close, quote.price_date, quote.stale
    return fallback, None, True


def mark_holdings_to_close(
    holdings: Sequence[Holding],
    cash_weight: float,
    quotes: Mapping[str, Quote],
    date: str,
    sleeve: str = "",
) -> MarkResult:
    """用 D 收盘盯市；缺失行情按最近收盘、当日收益 0 处理，不丢持仓。"""
    rows: list[PnlRow] = []
    returns: list[tuple[Holding, float, float | None, float | None, bool]] = []
    day_return = 0.0
    for holding in holdings:
        quote = quotes.get(holding.code)
        close_end, price_date, stale = _quote_close(quote, holding.close)
        close_start = holding.close
        if (
            quote is not None
            and not quote.stale
            and quote.price_date == date
            and quote.prev_close is not None
            and quote.prev_close > 0
        ):
            close_start = quote.prev_close
        ret = (
            0.0
            if close_start is None or close_end is None or close_start <= 0
            else close_end / close_start - 1.0
        )
        contribution = holding.weight * ret
        day_return += contribution
        stale = stale or price_date is None or price_date != date
        rows.append(
            PnlRow(
                date=date,
                code=holding.code,
                name=holding.name,
                weight_start=holding.weight,
                close_start=close_start,
                close_end=close_end,
                day_return=ret,
                contribution=contribution,
                stale=stale,
                sleeve=sleeve,
            )
        )
        returns.append((holding, ret, close_end, price_date, stale))

    denominator = 1.0 + day_return
    drifted: list[Holding] = []
    for holding, ret, close_end, price_date, _stale in returns:
        weight = holding.weight * (1.0 + ret) / denominator if denominator > 0 else 0.0
        drifted.append(
            Holding(
                code=holding.code,
                name=holding.name,
                weight=weight,
                close=close_end,
                price_date=price_date or holding.price_date,
                entry_date=holding.entry_date,
            )
        )
    cash_after = cash_weight / denominator if denominator > 0 else 0.0
    return MarkResult(
        day_return=day_return,
        cash_weight=cash_after,
        pnl=tuple(rows),
        drifted=tuple(drifted),
    )
