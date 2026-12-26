"""可执行目标过滤与收盘买卖清单生成（纯函数）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pentad.finance.allweather.engine.execution.valuation import EPS
from pentad.finance.allweather.engine.models import Holding, Quote, Trade


def _executable_target(
    target_weights: Mapping[str, float],
    drifted: Sequence[Holding],
    quotes: Mapping[str, Quote],
) -> tuple[dict[str, float], set[str]]:
    """过滤无法在 D 收盘成交的买入；卖出允许使用最近收盘。

    返回 (可执行目标权重, 被跳过的代码集合)。新增买入必须 D 有真实行情；
    已持有代码的加仓在缺行情时退回原权重，减仓/卖出仍可按最近收盘执行。
    """
    prev = {holding.code: holding for holding in drifted}
    executable: dict[str, float] = {}
    skipped: set[str] = set()
    for code, target_weight in target_weights.items():
        quote = quotes.get(code)
        has_today = quote is not None and quote.close is not None and not quote.stale
        old = prev.get(code)
        if has_today:
            executable[code] = float(target_weight)
            continue
        if old is None:
            skipped.add(code)
            continue
        # 不能加仓；减仓/清仓按最近收盘处理。
        executable[code] = min(float(target_weight), old.weight)
    # 已持有但不在目标里的代码：卖出（价格用最近收盘）。
    for code in prev:
        executable.setdefault(code, 0.0)
    return executable, skipped


def build_trades_to_target(
    *,
    date: str,
    reason: str,
    drifted: Sequence[Holding],
    executable_weights: Mapping[str, float],
    quotes: Mapping[str, Quote],
    names: Mapping[str, str | None],
) -> tuple[Trade, ...]:
    prev = {holding.code: holding for holding in drifted}
    codes = set(prev) | set(executable_weights)
    drafts: list[Trade] = []
    for code in codes:
        old = prev.get(code)
        prev_weight = old.weight if old is not None else 0.0
        target_weight = float(executable_weights.get(code, 0.0))
        delta = target_weight - prev_weight
        if abs(delta) < EPS:
            continue
        quote = quotes.get(code)
        if delta > 0:
            # 目标里的新增/加仓理论上已由 _executable_target 过滤过；这里再守一次。
            if quote is None or quote.close is None or quote.stale:
                continue
            price = quote.close
            price_date = quote.price_date
            stale = False
        else:
            if quote is not None and quote.close is not None:
                price = quote.close
                price_date = quote.price_date
                stale = quote.stale
            else:
                price = old.close if old is not None else None
                price_date = old.price_date if old is not None else None
                stale = True
        drafts.append(
            Trade(
                date=date,
                seq=0,
                code=code,
                name=names.get(code) or (old.name if old is not None else None),
                action="buy" if delta > 0 else "sell",
                prev_weight=prev_weight,
                target_weight=target_weight,
                delta_weight=delta,
                price=price,
                price_date=price_date,
                stale=stale,
                reason=reason,
            )
        )
    drafts.sort(key=lambda trade: (0 if trade.action == "sell" else 1, trade.code))
    return tuple(
        Trade(
            date=trade.date,
            seq=index,
            code=trade.code,
            name=trade.name,
            action=trade.action,
            prev_weight=trade.prev_weight,
            target_weight=trade.target_weight,
            delta_weight=trade.delta_weight,
            price=trade.price,
            price_date=trade.price_date,
            stale=trade.stale,
            reason=trade.reason,
        )
        for index, trade in enumerate(drafts, 1)
    )
