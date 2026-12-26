"""交易日历服务：刷新源端日历并回答交易日查询。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.finance.calendar.api import CalendarCoverage
from pentad.finance.calendar.internal import fetch, repository


class CalendarService:
    """只读写 trade_calendar；不依赖其他业务模块。"""

    def all_dates(self) -> list[str]:
        return repository.all_dates()

    def trading_days(
        self, start: str | None = None, end: str | None = None
    ) -> list[str]:
        dates = self.all_dates()
        return [
            day
            for day in dates
            if (start is None or day >= start) and (end is None or day <= end)
        ]

    def last_trading_day(self, on_or_before: str) -> str | None:
        return repository.last_trading_day(on_or_before)

    def is_trading_day(self, day: str) -> bool:
        return self.last_trading_day(day) == day

    def next_trading_day(self, day: str) -> str | None:
        for value in self.all_dates():
            if value > day:
                return value
        return None

    def previous_trading_day(self, day: str) -> str | None:
        rows = [value for value in self.all_dates() if value < day]
        return rows[-1] if rows else None

    def refresh(self, force: bool = False) -> dict[str, Any]:
        """全量刷新；源端为空或最大日期缩短时拒绝覆盖。"""
        dates = fetch.fetch_trade_dates(force=force)
        if not dates:
            return {"days": 0, "error": "交易日历拉取失败"}
        existing = self.all_dates()
        if existing and max(dates) < max(existing):
            return {
                "days": 0,
                "error": f"交易日历源端缩短：new_max={max(dates)} existing_max={max(existing)}，保留旧表",
            }
        return {"days": repository.replace_all(dates)}

    def coverage(self) -> CalendarCoverage:
        dates = self.all_dates()
        today = datetime.now().date().isoformat()
        return CalendarCoverage(
            today=today,
            first=dates[0] if dates else None,
            last=dates[-1] if dates else None,
            days=len(dates),
            latest_trading_day=self.last_trading_day(today),
        )
