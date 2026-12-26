"""盘后确认：把某个交易日的最终数据写入官方事实表。

顺序：ETF 日线终值 -> 指数 -> 复权审计 -> 宏观 -> 宏观广度 -> 排名 -> 全天候 append。
份额不在这里：它 T+1 独立补全。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

from pentad.application.runtime.watermarks import refresh_watermarks
from pentad.core.db import get_conn
from pentad.finance.allweather.api import AllWeatherAPI
from pentad.finance.api import MacroAPI, MarketDataAPI, RankingAPI
from pentad.finance.calendar.api import CalendarAPI

Report = Optional[Callable[[str], None]]


class SettleTradingDay:
    def __init__(
        self,
        calendar: CalendarAPI,
        market: MarketDataAPI,
        macro: MacroAPI,
        rankings: RankingAPI,
        allweather: AllWeatherAPI,
        repair: Any = None,
    ) -> None:
        self.calendar = calendar
        self.market = market
        self.macro = macro
        self.rankings = rankings
        self.allweather = allweather
        self.repair = repair

    def run(self, day: str, now: datetime | None = None, report: Report = None) -> dict[str, Any]:
        if not self.calendar.is_trading_day(day):
            raise ValueError(f"不是交易日: {day}")
        today = (now or datetime.now()).date().isoformat()
        if day == today and not self.market.final_bar_ready(now):
            raise RuntimeError(f"{day} 的 16:15 终值 K 线尚未就绪")

        steps: list[dict[str, Any]] = []

        def step(name: str, fn: Callable[[], Any]) -> Any:
            if report:
                report(name)
            result = fn()
            steps.append({"name": name, "result": result})
            return result

        daily = step("ETF 日线终值", lambda: self.market.ensure_daily(day, codes=self.market.active_codes()))
        if isinstance(daily, dict) and daily.get("blocked"):
            raise RuntimeError("ETF 日线抓取被限流，稍后重试")
        step("指数日线", lambda: self.market.ensure_index(day))
        step("复权审计", self.market.audit_adjustments)
        repaired = (
            self.repair.refresh_pending(end=day, now=now, report=report, check_quality=True)
            if self.repair is not None
            else None
        )
        if repaired and not repaired.get("skipped"):
            steps.append({"name": "历史变化修复", "result": repaired})
        else:
            step("宏观事实", lambda: self.macro.rebuild(day, day))
            step("宏观广度", lambda: self.macro.rebuild_breadth(day))
            step("每日排名", lambda: self.rankings.build_day(day))
            step("全天候日度", lambda: self.allweather.run_day_if_stale(day))
        watermarks = refresh_watermarks(get_conn())
        return {"day": day, "steps": steps, "watermarks": watermarks}
