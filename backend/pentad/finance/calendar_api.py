"""交易日历模块的对外接口（calendar 子包边界）。

其他模块只能 import 本文件里的 Protocol/DTO 或调用这里的工厂函数；不得直接
import repository/fetch/service 的内部实现。具体实现由
`calendar/internal/service.py::CalendarService` 提供。

读写拆分：
- `CalendarReader`：只读日历查询与覆盖度快照（页面/引擎/任务大量依赖，绝不写库）；
- `CalendarWriter`：`refresh` 联网刷新 `trade_calendar`（00:10 定时与手动重建的唯一入口）；
- 不提供读写合并别名：上层必须按用途声明 Reader 或 Writer。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol


@dataclass(frozen=True)
class CalendarCoverage:
    """交易日历的只读快照。"""

    today: str
    first: str | None
    last: str | None
    days: int
    latest_trading_day: str | None


class CalendarReader(Protocol):
    """交易日历只读接口：只读 `trade_calendar` 表，不联网、不写库。"""

    def all_dates(self) -> list[str]:
        """全部日历日期（升序，含休市标记日）；供轮动网格计算。"""
        ...

    def trading_days(self, start: str | None = None, end: str | None = None) -> list[str]:
        """[start, end] 内交易日列表（升序）；边界为 None 表示不限。"""
        ...

    def last_trading_day(self, on_or_before: str) -> str | None:
        """不晚于给定日期的最近交易日；无日历返回 None。"""
        ...

    def is_trading_day(self, day: str) -> bool:
        """给定日期是否交易日；无日历时返回 False。"""
        ...

    def next_trading_day(self, day: str) -> str | None:
        """严格晚于给定日期的下一交易日；无日历返回 None。"""
        ...

    def previous_trading_day(self, day: str) -> str | None:
        """严格早于给定日期的上一交易日；无日历返回 None。"""
        ...

    def coverage(self) -> CalendarCoverage:
        """日历覆盖度只读快照（今日、首尾日期、天数、最近交易日）；供状态页展示。"""
        ...


class CalendarWriter(Protocol):
    """交易日历刷新接口：唯一联网写 `trade_calendar` 的入口。"""

    def refresh(self, force: bool = False) -> dict[str, Any]:
        """刷新交易日历（联网，写入缺失区间）。

        `force=False` 时若覆盖已足够则跳过；返回 `{rows, from, to, error?...}` 摘要，
        联网失败在结果里带 `error` 字段而不抛异常。定时任务（00:10）与手动重建
        （RebuildAllData）都只经此入口。
        """
        ...


# 进程内单例；首次调用时才导入具体实现，测试可 monkeypatch 本模块 `_SERVICE` 替换。
if TYPE_CHECKING:
    from pentad.finance.calendar.internal.service import CalendarService

_SERVICE: CalendarService | None = None


def _service() -> CalendarService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.calendar.internal.service import CalendarService

        _SERVICE = CalendarService()
    return _SERVICE


def get_calendar_reader() -> CalendarReader:
    """返回日历只读接口（进程内单例）。"""
    return _service()


def get_calendar_writer() -> CalendarWriter:
    """返回日历刷新接口（与 Reader 同一单例）；仅刷新/重建用例使用。"""
    return _service()
