"""收盘调仓执行与持仓权重归一化（纯函数）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pentad.finance.allweather.engine.execution.trades import (
    _executable_target,
    build_trades_to_target,
)
from pentad.finance.allweather.engine.execution.valuation import EPS
from pentad.finance.allweather.engine.models import (
    Holding,
    Quote,
    RebalanceResult,
)


def execute_close_rebalance(
    *,
    date: str,
    reason: str,
    drifted: Sequence[Holding],
    target_weights: Mapping[str, float],
    quotes: Mapping[str, Quote],
    names: Mapping[str, str | None],
) -> RebalanceResult:
    """在 D 收盘把漂移后的持仓换到目标，返回收盘后持仓/交易/现金。"""
    executable, skipped = _executable_target(target_weights, drifted, quotes)
    prev = {holding.code: holding for holding in drifted}
    positions: list[Holding] = []
    for code, weight in sorted(executable.items()):
        if weight <= EPS:
            continue
        quote = quotes.get(code)
        has_today = quote is not None and quote.close is not None and not quote.stale
        old = prev.get(code)
        if has_today:
            close = quote.close
            price_date = quote.price_date
        else:
            close = old.close if old is not None else None
            price_date = old.price_date if old is not None else None
        positions.append(
            Holding(
                code=code,
                name=names.get(code) or (old.name if old is not None else None),
                weight=float(weight),
                close=close,
                price_date=price_date,
                entry_date=old.entry_date if old is not None else date,
            )
        )
    total = sum(holding.weight for holding in positions)
    cash_weight = max(0.0, 1.0 - total)
    trades = build_trades_to_target(
        date=date,
        reason=reason,
        drifted=drifted,
        executable_weights=executable,
        quotes=quotes,
        names=names,
    )
    turnover = sum(abs(trade.delta_weight) for trade in trades) / 2
    notes = []
    if skipped:
        notes.append("target_price_missing")
    return RebalanceResult(
        positions=tuple(positions),
        trades=trades,
        cash_weight=cash_weight,
        turnover=turnover,
        status="degraded" if skipped else "ok",
        note=",".join(notes),
        skipped=tuple(sorted(skipped)),
    )


def normalise_positions(
    positions: Sequence[Holding],
    cash_weight: float,
) -> tuple[tuple[Holding, ...], float]:
    """权重/现金固定到 8 位小数，保证全量重建和断点续跑完全一致。"""
    rounded = [
        Holding(
            code=holding.code,
            name=holding.name,
            weight=round(holding.weight, 8),
            close=holding.close,
            price_date=holding.price_date,
            entry_date=holding.entry_date,
        )
        for holding in positions
    ]
    total = sum(holding.weight for holding in rounded)
    if total > 1.0 and rounded:
        # 舍入导致的超额只从最大权重扣除，避免出现负现金。
        largest = max(range(len(rounded)), key=lambda index: rounded[index].weight)
        excess = total - 1.0
        item = rounded[largest]
        rounded[largest] = Holding(
            code=item.code,
            name=item.name,
            weight=round(max(0.0, item.weight - excess), 8),
            close=item.close,
            price_date=item.price_date,
            entry_date=item.entry_date,
        )
        total = sum(holding.weight for holding in rounded)
    cash = round(max(0.0, 1.0 - total), 8)
    return tuple(rounded), cash
