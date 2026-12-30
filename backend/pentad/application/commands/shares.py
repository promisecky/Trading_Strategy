"""份额补全：独立任务，T+1 发布，不参与盘后 official 链。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from pentad.application.runtime.watermarks import set_watermark
from pentad.core.db import get_conn
from pentad.finance.calendar_api import CalendarReader
from pentad.finance.marketdata_api import MarketDataWriter

Report = Optional[Callable[[str], None]]


def _latest_share_date(day: str) -> str | None:
    row = get_conn().execute("SELECT MAX(date) FROM etf_shares WHERE date <= ?", (day,)).fetchone()
    return str(row[0])[:10] if row and row[0] else None


class BackfillShares:
    """份额补全用例：日历查询只读，份额/折算甄别写入只经 MarketDataWriter。"""

    def __init__(
        self, calendar: CalendarReader, market: MarketDataWriter, repair: Any = None
    ) -> None:
        self.calendar = calendar
        self.market = market
        self.repair = repair

    def run_for_previous(self, now: datetime | None = None, report: Report = None) -> dict[str, Any]:
        """夜间任务：补上一个交易日的份额（周五份额在周六 00:10 拉）。"""
        today = (now or datetime.now()).date()
        target = self.calendar.last_trading_day((today - timedelta(days=1)).isoformat())
        if target is None:
            return {"skipped": True, "reason": "没有上一个交易日"}
        return self.run(target, recent_days=2, report=report)

    def run(self, day: str, recent_days: int = 2, report: Report = None) -> dict[str, Any]:
        if report:
            report(f"补全份额 {day}")
        result = self.market.ensure_shares(day, recent_days=recent_days)
        latest = _latest_share_date(day)
        if latest != day:
            raise RuntimeError(f"份额尚未发布: {day} (latest={latest})")
        conversions = self.market.detect_share_conversions(since=day)
        repaired = (
            self.repair.refresh_pending(end=day, report=report, check_quality=True)
            if self.repair is not None
            else None
        )
        set_watermark(get_conn(), "shares", latest)
        return {**result, "latest": latest, "conversions": conversions, "repair": repaired}

    def run_range(self, start: str, end: str, report: Report = None) -> dict[str, Any]:
        if report:
            report(f"补全份额 {start} ~ {end}")
        result = self.market.ensure_shares(end, recent_days=0)
        latest = _latest_share_date(end)
        conversions = self.market.detect_share_conversions(since=start)
        repaired = (
            self.repair.refresh_pending(end=end, report=report, check_quality=True)
            if self.repair is not None
            else None
        )
        set_watermark(get_conn(), "shares", latest)
        return {**result, "start": start, "end": end, "latest": latest, "conversions": conversions, "repair": repaired}
