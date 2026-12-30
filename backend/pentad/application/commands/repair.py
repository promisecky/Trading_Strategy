"""ETF 历史变化后的派生数据修复：宏观事实 → 每日排名 → 全天候。

触发方式：
- 盘后确认/份额补全/重建等写入链路完成数据 patch 后，消费 `etf_data_change` 待修复记录；
- Ops 手动触发或自检查询后按指定区间重算。

修复不修改原始行情/份额/事件表，只重算依赖这些原始事实的派生表。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from pentad.application.runtime.watermarks import refresh_watermarks
from pentad.core.db import get_conn
from pentad.finance.allweather_api import AllWeatherWriter
from pentad.finance.calendar_api import CalendarReader
from pentad.finance.macro_api import MacroWriter
from pentad.finance.quality_api import QualityReader, QualityWriter
from pentad.finance.rankings_api import RankingWriter

Report = Optional[Callable[[str], None]]


@dataclass(frozen=True)
class DerivedRepairRequest:
    """一次派生数据区间修复请求。"""

    start: str
    end: str
    reason: str = ""
    rebuild_macro: bool = True
    rebuild_rankings: bool = True
    rebuild_allweather: bool = True
    rebuild_breadth: bool = True


class RepairDerivedData:
    """按依赖顺序重算受影响历史区间的宏观、排名和全天候。

    待修复记录与自检计划走 `MarketDataReader`（只读），标记 repaired / 版本同步与
    派生表重算走各模块 `Writer`；日历查询只读。
    """

    def __init__(
        self,
        calendar: CalendarReader,
        quality_reader: QualityReader,
        quality_writer: QualityWriter,
        macro: MacroWriter,
        rankings: RankingWriter,
        allweather: AllWeatherWriter,
    ) -> None:
        self.calendar = calendar
        self.quality_reader = quality_reader
        self.quality_writer = quality_writer
        self.macro = macro
        self.rankings = rankings
        self.allweather = allweather

    def run(self, request: DerivedRepairRequest, report: Report = None) -> dict[str, Any]:
        """重算 [start, end] 内所有交易日的宏观、排名和全天候。

        前置条件：原始数据 patch 已落库；全天候从区间起点前一个交易日 checkpoint
        接续（区间起点为最早受影响交易日）。区间内无交易日时直接跳过，不抛错。
        副作用：只写派生表，不修改原始行情/份额/复权事件表。
        """
        days = self.calendar.trading_days(request.start, request.end)
        if not days:
            return {
                "skipped": True,
                "reason": f"区间 {request.start}~{request.end} 内没有交易日",
                "start": request.start,
                "end": request.end,
            }
        start_day, end_day = days[0], days[-1]
        steps: list[dict[str, Any]] = []

        def step(name: str, fn: Callable[[], Any]) -> Any:
            if report:
                report(name)
            result = fn()
            steps.append({"name": name, "result": result})
            return result

        if request.rebuild_macro:
            step("宏观事实", lambda: self.macro.rebuild(start_day, end_day))
            if request.rebuild_breadth:
                step("宏观广度", lambda: self.macro.rebuild_breadth(end_day))
        if request.rebuild_rankings:
            def rebuild_rankings() -> dict[str, Any]:
                build_range = getattr(self.rankings, "build_range", None)
                if callable(build_range):
                    if report:
                        report(f"排名 NumPy 任务 {start_day} ~ {end_day}")
                    return build_range(start_day, end_day)
                built = 0
                for index, day in enumerate(days, 1):
                    if report:
                        report(f"排名 {index}/{len(days)} {day}")
                    self.rankings.build_day(day)
                    built += 1
                return {"days": built}

            step("每日排名", rebuild_rankings)
        if request.rebuild_allweather:
            step("全天候重建", lambda: self.allweather.run(start_day, end_day, reset=True))
        watermarks = refresh_watermarks(get_conn())
        self.quality_writer.sync_derived_revisions(end_day)
        return {
            "skipped": False,
            "start": start_day,
            "end": end_day,
            "days": len(days),
            "reason": request.reason,
            "steps": steps,
            "watermarks": watermarks,
        }

    def refresh_pending(
        self,
        *,
        end: str | None = None,
        now: datetime | None = None,
        report: Report = None,
        check_quality: bool = False,
    ) -> dict[str, Any]:
        """消费待修复历史变化，从最早变化日起重算到当前数据最新日并标记完成。

        盘后确认、份额补全等 patch 写入完成后调用；没有待修复记录且
        check_quality=True 时再运行一次自检，发现可重算修复的历史口径问题
        （例如主题份额增长未按拆分归一）也会触发修复。没有问题时返回 skipped，
        不触碰任何表。若已有派生数据晚于 end，会自动把修复终点延伸到最新派生日期，
        避免截断已有全天候历史。
        """
        changes = self.quality_reader.pending_data_changes()
        if not changes:
            if not check_quality:
                return {"skipped": True, "reason": "没有待修复的 ETF 历史变化", "pending": 0}
            plan = self.quality_reader.data_repair_plan()
            if not plan.get("required") or not plan.get("start"):
                return {
                    "skipped": True,
                    "reason": "自检未发现需要重算的派生口径问题",
                    "pending": 0,
                    "self_check": plan.get("report"),
                }
            target_end = end or self.calendar.last_trading_day(
                (now or datetime.now()).date().isoformat()
            )
            if not target_end:
                return {"skipped": True, "reason": "没有可用交易日", "pending": 0}
            try:
                latest_row = get_conn().execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()
                if latest_row and latest_row[0] and str(latest_row[0])[:10] > target_end:
                    target_end = str(latest_row[0])[:10]
            except Exception:  # noqa: BLE001
                pass
            start = str(plan["start"])[:10]
            if start > target_end:
                return {
                    "skipped": True,
                    "reason": "自检发现的问题晚于当前派生数据区间",
                    "pending": 0,
                    "self_check": plan.get("report"),
                }
            repair = self.run(
                DerivedRepairRequest(
                    start=start,
                    end=target_end,
                    reason="自检修复: " + "；".join(plan.get("reasons") or []),
                    rebuild_macro=bool(plan.get("rebuild_macro", True)),
                    rebuild_rankings=bool(plan.get("rebuild_rankings", True)),
                    rebuild_allweather=bool(plan.get("rebuild_allweather", True)),
                ),
                report=report,
            )
            repair["self_check_plan"] = {
                "start": start,
                "reasons": plan.get("reasons") or [],
            }
            return repair
        valid = [item for item in changes if item.get("repair_from")]
        if not valid:
            return {"skipped": True, "reason": "待修复记录缺少 repair_from", "pending": len(changes)}
        start = min(str(item["repair_from"])[:10] for item in valid)
        target_end = end or self.calendar.last_trading_day((now or datetime.now()).date().isoformat())
        if not target_end:
            return {"skipped": True, "reason": "没有可用交易日", "pending": len(changes)}
        try:
            latest_row = get_conn().execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()
            if latest_row and latest_row[0] and str(latest_row[0])[:10] > target_end:
                target_end = str(latest_row[0])[:10]
        except Exception:  # noqa: BLE001 - 测试或极简库可能尚无派生表
            pass
        if start > target_end:
            marked = self.quality_writer.mark_data_changes_repaired(
                [int(item["id"]) for item in valid if str(item["repair_from"])[:10] <= target_end],
                target_end,
            )
            return {
                "skipped": True,
                "reason": "变化日期晚于当前派生数据区间",
                "pending": len(changes),
                "marked": marked,
            }
        repair = self.run(
            DerivedRepairRequest(
                start=start,
                end=target_end,
                reason="自动修复 ETF 历史变化",
            ),
            report=report,
        )
        if not repair.get("skipped"):
            ids = [
                int(item["id"])
                for item in valid
                if str(item["repair_from"])[:10] <= str(repair["end"])[:10]
            ]
            marked = self.quality_writer.mark_data_changes_repaired(ids, str(repair["end"]))
            repair["pending"] = {
                "total": len(changes),
                "repaired": marked,
                "from": start,
                "to": repair["end"],
            }
        return repair

    def acknowledge(self, *, rebuilt_from: str, rebuilt_until: str) -> dict[str, Any]:
        """重建流程完整覆盖派生区间后，标记该区间内的待修复变化并同步版本标记。"""
        changes = self.quality_reader.pending_data_changes()
        ids = [
            int(item["id"])
            for item in changes
            if rebuilt_from <= str(item["repair_from"])[:10] <= rebuilt_until
        ]
        marked = self.quality_writer.mark_data_changes_repaired(ids, rebuilt_until) if ids else 0
        self.quality_writer.sync_derived_revisions(rebuilt_until)
        return {"repaired": marked, "from": rebuilt_from, "to": rebuilt_until}
