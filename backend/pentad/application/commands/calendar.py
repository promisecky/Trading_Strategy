"""刷新交易日历：独立任务，不参与业务数据链。"""

from __future__ import annotations

from typing import Any, Callable, Optional

from pentad.application.runtime.watermarks import set_watermark
from pentad.core.db import get_conn
from pentad.finance.calendar_api import CalendarReader, CalendarWriter

Report = Optional[Callable[[str], None]]


class RefreshCalendar:
    """交易日历刷新用例：查询走 CalendarReader，联网刷新只走 CalendarWriter。"""

    def __init__(self, calendar: CalendarReader, calendar_writer: CalendarWriter) -> None:
        self.calendar = calendar
        self.calendar_writer = calendar_writer

    def last_trading_day(self, on_or_before: str) -> str | None:
        return self.calendar.last_trading_day(on_or_before)

    def is_trading_day(self, day: str) -> bool:
        return self.calendar.is_trading_day(day)

    def next_trading_day(self, day: str) -> str | None:
        return self.calendar.next_trading_day(day)

    def trading_days(self, start: str | None = None, end: str | None = None) -> list[str]:
        return self.calendar.trading_days(start, end)

    def run(self, report: Report = None) -> dict[str, Any]:
        if report:
            report("刷新交易日历")
        result = self.calendar_writer.refresh(force=True)
        if not result.get("error"):
            coverage = self.calendar.coverage()
            set_watermark(get_conn(), "calendar", coverage.latest_trading_day)
        return result
