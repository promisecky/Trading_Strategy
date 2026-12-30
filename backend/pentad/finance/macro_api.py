"""L2 宏观事实模块对外接口（macro 子包边界）。

分层位置：本文件是 macro 的唯一对外边界；上层只依赖这里的 Protocol 与工厂函数，
不得 import `macro.*` 内部实现。具体实现由 `macro/service.py::MacroService` 提供，
内部分派到 `numpy_task.py`（区间重建，唯一写入口）、`build.py`、`history.py`、
`snapshot.py` 与 `regime.py`。

读写拆分：
- `MacroReader`：只读查询宏观事实与纯函数象限判定，不写任何表；
- `MacroWriter`：重建 `fact_macro_daily` / `fact_macro_breadth` / 拆分事实等派生表；
- 不提供读写合并别名：上层必须按用途声明 Reader 或 Writer。

宏观页数据字典所需的只读明细（breadth 物化快照读取、区间历史序列、拆分日度/事件行）
均为 `MacroReader` 的 conn 型方法，实现委托 `macro/snapshot|history` 与共享事实仓，
上层不再 import `finance/data/store` 与 `macro.*` 内部路径。
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.macro.split_facts import SPLIT_FACT_WINDOW_DAYS

__all__ = [
    "SPLIT_FACT_WINDOW_DAYS",
    "MacroReader",
    "MacroWriter",
    "get_macro_reader",
    "get_macro_writer",
]


class MacroReader(Protocol):
    """L2 宏观事实只读接口。"""

    def history(self) -> list[dict[str, Any]]:
        """全部宏观日度历史（升序）；只读 `fact_macro_daily`，供宏观页/记录页展示。"""
        ...

    def history_range(
        self,
        conn: sqlite3.Connection,
        start: str | None = None,
        end: str | None = None,
    ) -> list[dict[str, Any]]:
        """[start, end] 宏观日线序列（含指数 OHLC，供图表）；只读，委托 `history.macro_history`。"""
        ...

    def latest_breadth_snapshot(
        self, conn: sqlite3.Connection, as_of: str, macro: dict[str, Any]
    ) -> dict[str, Any] | None:
        """读取某日已物化的 breadth 快照（逐 ETF MA60 明细 + 主题聚合）；
        无快照返回 None（不现算，物化由盘后任务负责）。只读。"""
        ...

    def split_daily_rows(
        self, conn: sqlite3.Connection, start: str | None = None, end: str | None = None
    ) -> list[dict[str, Any]]:
        """区间拆分日度事实行（含滚动 20 日口径）；只读 `fact_macro_split_daily`。"""
        ...

    def split_event_rows(
        self, conn: sqlite3.Connection, start: str | None = None, end: str | None = None
    ) -> list[dict[str, Any]]:
        """区间拆分事件明细行（code/name/ratio）；只读 `fact_macro_split_event`。"""
        ...

    def regime(self, below_ma250: Any, breadth: Any, threshold: Any) -> str | None:
        """纯函数象限判定：输入 HS300 是否低于 MA250、广度与阈值，返回象限标签；
        输入不足以判定时返回 None。不落库、不读库。"""
        ...


class MacroWriter(Protocol):
    """L2 宏观事实重建接口：只写 `fact_macro_*` 派生表，不触碰 L1 原始表。"""

    def rebuild(self, start: str, end: str | None = None) -> dict[str, Any]:
        """按区间重建宏观事实与客观份额拆分事实（NumPy 任务，唯一写入口）。

        `start..end` 内逐交易日重算 breadth60/HS300-MA250/涨跌统计与拆分日度/事件
        聚合；写 `fact_macro_daily`、`fact_macro_split_daily`、`fact_macro_split_event`。
        依赖 L1 数据已落库；返回重建天数与末日摘要。
        """
        ...

    def rebuild_breadth(self, day: str) -> dict[str, Any]:
        """物化某日 `fact_macro_breadth`（逐 ETF MA59 行）；当日宏观事实缺失时返回
        `{"rows": 0}` 不写表；返回写入行数。"""
        ...

    def backfill_up_ratio_ma10(self) -> dict[str, Any]:
        """补齐历史 `up_ratio_ma10` 列（种子恢复后的一次性口径修复）；只写
        `fact_macro_daily`，返回更新行数。"""
        ...


# 进程内单例：Reader/Writer 共用同一个 MacroService 实例，保证派生表写入口唯一。
if TYPE_CHECKING:
    from pentad.finance.macro.service import MacroService

_SERVICE: MacroService | None = None


def _service() -> MacroService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.macro.service import MacroService

        _SERVICE = MacroService()
    return _SERVICE


def get_macro_reader() -> MacroReader:
    """返回 L2 只读接口（进程内单例）。"""
    return _service()


def get_macro_writer() -> MacroWriter:
    """返回 L2 重建接口（与 Reader 同一单例）；仅结算/重建等写入用例使用。"""
    return _service()
