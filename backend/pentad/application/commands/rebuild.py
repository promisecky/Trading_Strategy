"""全量重建：手动冷启动/修复，不参与定时调度。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from pentad.application.runtime.watermarks import refresh_watermarks
from pentad.application.seed import SeedStore
from pentad.core.db import get_conn
from pentad.finance.allweather_api import AllWeatherWriter
from pentad.finance.calendar_api import CalendarReader, CalendarWriter
from pentad.finance.classification_api import ClassificationWriter
from pentad.finance.macro_api import MacroWriter
from pentad.finance.marketdata_api import MarketDataWriter
from pentad.finance.rankings_api import CORE_ANCHOR, RankingWriter

Report = Optional[Callable[[str], None]]
_DERIVED_REQUIRED_TABLES = ("fact_macro_daily", "ranking_run", "allweather_state_daily")


def _derived_tables_missing(conn: Any) -> bool:
    """源数据种子不含派生表：关键派生表为空时需从源数据全区间重建。"""
    for table in _DERIVED_REQUIRED_TABLES:
        try:
            row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        except sqlite3.Error:
            return True
        if not row or not int(row[0] or 0):
            return True
    return False


@dataclass(frozen=True)
class RebuildRequest:
    start: str | None = None
    end: str | None = None
    marketdata: bool = True
    shares: bool = True
    macro: bool = True
    rankings: bool = True
    allweather: bool = True
    reset_allweather: bool = False
    breadth_end_only: bool = True
    use_seed: bool = True


class RebuildAllData:
    """全量重建用例：日历查询只读 + 日历刷新走 Writer，其余全部走各模块 Writer。"""

    def __init__(
        self,
        calendar: CalendarReader,
        calendar_writer: CalendarWriter,
        market: MarketDataWriter,
        classification: ClassificationWriter,
        macro: MacroWriter,
        rankings: RankingWriter,
        allweather: AllWeatherWriter,
        seed: SeedStore | None = None,
        repair: Any = None,
    ) -> None:
        self.calendar = calendar
        self.calendar_writer = calendar_writer
        self.market = market
        self.classification = classification
        self.macro = macro
        self.rankings = rankings
        self.allweather = allweather
        self.seed = seed
        self.repair = repair

    def run(self, request: RebuildRequest, report: Report = None) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []

        def step(name: str, fn: Callable[[], Any]) -> Any:
            if report:
                report(name)
            result = fn()
            steps.append({"name": name, "result": result})
            return result

        seed_result: dict[str, Any] | None = None
        if request.use_seed and self.seed is not None:
            def seed_progress(table: str, done: int, total: int) -> None:
                if report:
                    report(f"种子 {table} {done}/{total}")

            restored = step(
                "种子数据",
                lambda: self.seed.restore(get_conn(), on_rows=seed_progress),
            )
            if not restored.get("skipped"):
                seed_result = restored
                step("ETF 静态分类", self.classification.sync_static_etf_categories)
                step("宏观10日均值补齐", self.macro.backfill_up_ratio_ma10)
        seed_cutoff = (
            str(seed_result.get("cutoff"))[:10]
            if seed_result is not None and seed_result.get("cutoff")
            else None
        )

        step("交易日历", lambda: self.calendar_writer.refresh(force=True))
        end = request.end or self.calendar.last_trading_day(datetime.now().date().isoformat())
        if end is None:
            raise RuntimeError("没有可用交易日")
        if seed_cutoff and seed_cutoff > end:
            raise ValueError(f"种子截止日 {seed_cutoff} 晚于请求截止日 {end}")
        start = request.start or CORE_ANCHOR
        if start > end:
            raise ValueError(f"start={start} 晚于 end={end}")

        from_seed = seed_cutoff is not None
        seed_complete = bool(seed_cutoff and seed_cutoff >= end)
        derived_missing = from_seed and _derived_tables_missing(get_conn())
        full_rebuild_covered = False
        ack_from = start
        if from_seed and (not seed_complete or derived_missing):
            if not seed_complete:
                # 种子只负责截止日前的源数据；之后的日期继续走在线增量。
                step("ETF 清单", self.market.refresh_universe)
                if request.marketdata:
                    step(
                        "ETF 增量日线",
                        lambda: self.market.backfill_daily_incremental(seed_cutoff),
                    )
                    step("指数增量", self.market.backfill_index)
                if request.shares:
                    step("份额增量", lambda: self.market.backfill_shares_range(end))
                    step("份额折算甄别", self.market.detect_share_conversions)
                step("复权审计", self.market.audit_adjustments)
            else:
                steps.append(
                    {
                        "name": "在线补齐",
                        "result": {"skipped": f"种子源数据已覆盖到 {seed_cutoff}，跳过联网拉取"},
                    }
                )

            # 源数据种子不含派生表：派生表为空时从 start 全区间用 NumPy 任务重建。
            derived_start = start if derived_missing else max(start, seed_cutoff)
            if derived_missing:
                ack_from = derived_start
            if request.macro:
                step("宏观事实", lambda: self.macro.rebuild(derived_start, end))
                if request.breadth_end_only:
                    step("宏观广度（末日）", lambda: self.macro.rebuild_breadth(end))

            if request.rankings:
                days = self.calendar.trading_days(derived_start, end)
                if not derived_missing:
                    days = [day for day in days if day > seed_cutoff]
                if days:
                    build_range = getattr(self.rankings, "build_range", None)
                    if callable(build_range):
                        step(
                            "每日排名",
                            lambda: build_range(days[0], days[-1]),
                        )
                    else:
                        for index, day in enumerate(days, 1):
                            if report:
                                report(f"排名 {index}/{len(days)} {day}")
                            self.rankings.build_day(day)
                        steps.append({"name": "每日排名", "result": {"days": len(days)}})
                else:
                    steps.append({"name": "每日排名", "result": {"days": 0}})

            if request.allweather:
                aw_start = start if (request.reset_allweather or derived_missing) else seed_cutoff
                step(
                    "全天候重建",
                    lambda: self.allweather.run(
                        aw_start,
                        end,
                        reset=bool(request.reset_allweather or derived_missing),
                    ),
                )
            if derived_missing:
                full_rebuild_covered = bool(
                    request.macro and request.rankings and request.allweather
                )
        elif seed_complete:
            if request.allweather and request.reset_allweather:
                step(
                    "全天候重建",
                    lambda: self.allweather.run(start, end, reset=True),
                )
            steps.append(
                {
                    "name": "在线补齐",
                    "result": {"skipped": f"种子已覆盖到 {seed_cutoff}，无需联网补齐"},
                }
            )
        else:
            # 没有种子或种子不可用时，保持原来的全量在线路径。
            full_rebuild_covered = bool(
                request.macro and request.rankings and request.allweather
            )
            step("ETF 清单", self.market.refresh_universe)
            # 分类实体必须先于宏观事实/主题份额因子初始化。
            step("ETF 静态分类", self.classification.sync_static_etf_categories)
            if request.marketdata:
                step("ETF 全历史日线", self.market.backfill_daily_full)
                step("指数全历史", self.market.backfill_index)
            if request.shares:
                step("份额全历史", lambda: self.market.backfill_shares_range(end))
                step("份额折算甄别", self.market.detect_share_conversions)
            step("复权审计", self.market.audit_adjustments)

            if request.macro:
                step("宏观事实", lambda: self.macro.rebuild(start, end))
                if request.breadth_end_only:
                    step("宏观广度（末日）", lambda: self.macro.rebuild_breadth(end))

            if request.rankings:
                days = self.calendar.trading_days(start, end)
                build_range = getattr(self.rankings, "build_range", None)
                if callable(build_range) and days:
                    step(
                        "每日排名",
                        lambda: build_range(days[0], days[-1]),
                    )
                else:
                    for index, day in enumerate(days, 1):
                        if report:
                            report(f"排名 {index}/{len(days)} {day}")
                        self.rankings.build_day(day)
                    steps.append({"name": "每日排名", "result": {"days": len(days)}})

            if request.allweather:
                step(
                    "全天候重建",
                    lambda: self.allweather.run(start, end, reset=request.reset_allweather),
                )

        watermarks = refresh_watermarks(get_conn())
        acknowledged: dict[str, Any] | None = None
        if self.repair is not None and full_rebuild_covered:
            acknowledged = self.repair.acknowledge(rebuilt_from=ack_from, rebuilt_until=end)
        return {
            "start": start,
            "end": end,
            "seed": seed_result,
            "steps": steps,
            "watermarks": watermarks,
            **({"repair_ack": acknowledged} if acknowledged is not None else {}),
        }
