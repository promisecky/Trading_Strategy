"""今日读模型公共工具：服务端时间、交易日与固定调仓日历字段。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.finance.allweather_api import (
    is_entry_node,
    is_rebalance_node,
    next_entry_node,
    next_rebalance_node,
    trading_days_between,
)


def _now(now: datetime | None = None) -> datetime:
    return now or datetime.now()


def _today(moment: datetime) -> str:
    return moment.date().isoformat()


def rebalance_calendar(readers: Readers, today: str) -> dict[str, Any]:
    """今日是否为轮动/允许建仓节点 + 下一个节点；非交易日只给日期，不给剩余交易日。

    只读：日历来自注入的 `Readers.calendar`，节点判定为 allweather 引擎纯函数。
    """
    calendar = readers.calendar
    dates = tuple(calendar.all_dates())
    is_trading = calendar.is_trading_day(today)
    is_rebalance_day = bool(
        is_trading and today in dates and is_rebalance_node(dates, today)
    )
    is_entry_day = bool(
        is_trading and today in dates and is_entry_node(dates, today)
    )
    base = today if is_trading else calendar.last_trading_day(today)
    next_date = next_rebalance_node(dates, base) if base else None
    next_entry_date = next_entry_node(dates, base) if base else None
    remaining = (
        trading_days_between(dates, base, next_date)
        if base and next_date and base == today
        else None
    )
    entry_remaining = (
        trading_days_between(dates, base, next_entry_date)
        if base and next_entry_date and base == today
        else None
    )
    return {
        "is_rebalance_day": is_rebalance_day,
        "next_rebalance_date": next_date,
        "trading_days_to_rebalance": remaining,
        "is_entry_day": is_entry_day,
        "next_entry_date": next_entry_date,
        "trading_days_to_entry": entry_remaining,
    }
