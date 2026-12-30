"""数据质量域对外接口（finance/quality_api.py 门面）。

分层位置：本文件是 quality 域的唯一对外边界；上层只依赖这里的 Protocol、工厂与
`record_change` 函数，不得 import `quality.*` 内部实现。实现由
`quality/service.py::QualityService` 提供，薄委托 `quality/changes.py`（审计日志）
与 `quality/inspection.py`（自检）；表实体 `etf_data_change`（表名字典见
`quality/schema.py`），本域是其唯一读写入口集合。

读写拆分：
- `QualityReader`：待修复记录、自检报告、修复计划与 pending 计数；
- `QualityWriter`：标记 repaired、同步派生版本标记；
- `record_change`（模块级函数 re-export）：marketdata/classification 写入方在产生
  历史变化时记录审计行——同一实现路径，不构成第二写入者。
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.quality.changes import record_change  # noqa: F401 — 审计日志唯一记录入口

__all__ = [
    "QualityReader",
    "QualityWriter",
    "get_quality_reader",
    "get_quality_writer",
    "record_change",
]


class QualityReader(Protocol):
    """数据质量只读接口：待修复变化、自检与修复计划；不写任何表。"""

    def pending_data_changes(self) -> list[dict[str, Any]]:
        """尚未被派生修复消费的 `etf_data_change` 待修复记录列表；只读。"""
        ...

    def pending_change_count(self, conn: sqlite3.Connection | None = None) -> int:
        """待派生修复的历史变化条数；只读。"""
        ...

    def data_self_check(self, limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]:
        """只读运行 ETF 原始数据与派生口径自检，返回结构化报告 dict。"""
        ...

    def data_repair_plan(self) -> dict[str, Any]:
        """运行自检并给出派生修复建议 `{required, start, reasons, report...}`；只读。"""
        ...

    def data_quality_report(self, limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]:
        """自检报告 + 修复计划的运维形状 `{**report, repair_plan}`；只读，供 Ops 页。"""
        ...


class QualityWriter(Protocol):
    """数据质量写接口：修复消费标记；仅派生修复链路调用。"""

    def mark_data_changes_repaired(self, ids: list[int], repaired_until: str) -> int:
        """把已重算完成的待修复历史变化标记为 repaired；返回标记条数。"""
        ...

    def sync_derived_revisions(self, repaired_until: str) -> dict[str, Any]:
        """记录派生数据已同步到当前 qfq/份额/分类版本；写派生版本标记。"""
        ...


if TYPE_CHECKING:
    from pentad.finance.quality.service import QualityService

_SERVICE: QualityService | None = None


def _service() -> QualityService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.quality.service import QualityService

        _SERVICE = QualityService()
    return _SERVICE


def get_quality_reader() -> QualityReader:
    """返回质量只读接口（进程内单例）。"""
    return _service()


def get_quality_writer() -> QualityWriter:
    """返回质量写接口（与 Reader 同一单例）；仅派生修复用例使用。"""
    return _service()
