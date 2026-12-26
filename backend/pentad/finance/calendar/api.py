"""交易日历模块的对外接口。

其他模块只能 import 本文件里的 Protocol/DTO 或调用 `get_api()`；不得直接
import repository/fetch/service 的内部实现。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class CalendarCoverage:
    """交易日历的只读快照。"""

    today: str
    first: str | None
    last: str | None
    days: int
    latest_trading_day: str | None


class CalendarAPI(Protocol):
    """交易日历的进程内接口。"""

    def all_dates(self) -> list[str]: ...

    def trading_days(
        self, start: str | None = None, end: str | None = None
    ) -> list[str]: ...

    def last_trading_day(self, on_or_before: str) -> str | None: ...

    def is_trading_day(self, day: str) -> bool: ...

    def next_trading_day(self, day: str) -> str | None: ...

    def previous_trading_day(self, day: str) -> str | None: ...

    def refresh(self, force: bool = False) -> dict[str, Any]: ...

    def coverage(self) -> CalendarCoverage: ...


_API: CalendarAPI | None = None


def get_api() -> CalendarAPI:
    """进程内单例；测试可通过 monkeypatch 本模块的 `_API` 替换。"""
    global _API
    if _API is None:
        from pentad.finance.calendar.internal.service import CalendarService

        _API = CalendarService()
    return _API
