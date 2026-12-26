"""交易日历的纯函数：只回答“隔了几个交易日”和“今天是不是固定调仓节点”。"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence

from pentad.finance.rankings.constants import (
    CORE_ANCHOR,
    ENTRY_EVERY,
    ENTRY_OFFSET,
    REBALANCE_EVERY,
    REBALANCE_OFFSET,
)
from pentad.finance.rankings.scoring.core.rebalance import should_rebalance


def trading_days_between(calendar: tuple[str, ...], start: str | None, end: str) -> int | None:
    """start 之后、end（含）之前的交易日数；start 为空或不在日历返回 None。

    last_rebalance 当天为 0，下一个交易日为 1；仅用于展示实际间隔，
    不再作为是否调仓的依据。
    """
    if not start:
        return None
    lo = bisect_left(calendar, start)
    hi = bisect_left(calendar, end)
    if lo >= len(calendar) or calendar[lo] != start or hi >= len(calendar) or calendar[hi] != end:
        return None
    return max(0, hi - lo)


def _next_node(
    calendar: Sequence[str],
    day: str,
    *,
    anchor: str,
    step: int,
    offset: int,
) -> str | None:
    """通用节点算法：day 之后的下一个节点（严格未来）。"""
    idx = bisect_left(calendar, day)
    if idx >= len(calendar) or calendar[idx] != day:
        return None
    start = bisect_left(calendar, anchor)
    if start >= len(calendar) or calendar[start] != anchor:
        return None
    rem = (idx - start - offset) % step
    nxt = idx + step - rem
    return calendar[nxt] if nxt < len(calendar) else None


def is_rebalance_node(
    calendar: Sequence[str],
    day: str,
    anchor: str = CORE_ANCHOR,
    step: int = REBALANCE_EVERY,
    offset: int = REBALANCE_OFFSET,
) -> bool:
    """S6.4.0 轮动节点：从 CORE_ANCHOR 起每 step 个交易日、偏移 offset 一个节点。

    与排名/core 共用同一网格；防御切换等临时交易不会移动后续节点。
    结构性质：offset=4 为偶数、step=6 为偶数，故 6k+4 恒为偶数——
    每个轮动日必然也是允许建仓/转攻的偶数日（轮动网格是偶数日网格的子集）。
    """
    return should_rebalance(calendar, day, anchor, step, offset)


def next_rebalance_node(
    calendar: Sequence[str],
    day: str,
    anchor: str = CORE_ANCHOR,
    step: int = REBALANCE_EVERY,
    offset: int = REBALANCE_OFFSET,
) -> str | None:
    """day 之后的下一个轮动节点（严格未来）；日历不足或输入不在日历返回 None。"""
    return _next_node(calendar, day, anchor=anchor, step=step, offset=offset)


def is_entry_node(
    calendar: Sequence[str],
    day: str,
    anchor: str = CORE_ANCHOR,
    step: int = ENTRY_EVERY,
    offset: int = ENTRY_OFFSET,
) -> bool:
    """偶数允许建仓/转攻节点：从 CORE_ANCHOR 起每 step 个交易日一个节点。"""
    return should_rebalance(calendar, day, anchor, step, offset)


def next_entry_node(
    calendar: Sequence[str],
    day: str,
    anchor: str = CORE_ANCHOR,
    step: int = ENTRY_EVERY,
    offset: int = ENTRY_OFFSET,
) -> str | None:
    """day 之后的下一个允许建仓/转攻节点（严格未来）。"""
    return _next_node(calendar, day, anchor=anchor, step=step, offset=offset)
