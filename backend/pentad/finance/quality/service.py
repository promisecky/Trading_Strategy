"""数据质量域服务：`etf_data_change` 变化审计、自检与派生修复计划。

分层位置：quality 域实现（`quality_api` 的 QualityReader/QualityWriter）。
审计日志属机制层：marketdata/classification 的写入方经 `quality_api.record_change`
记录历史变化；本域是唯一读写 `etf_data_change` 的入口集合。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.quality import changes
from pentad.finance.quality import inspection as quality


class QualityService:
    """实现 QualityReader / QualityWriter；进程内单例。"""

    # ---- Reader（只读） ----

    def pending_data_changes(self) -> list[dict[str, Any]]:
        """尚未被派生修复消费的 `etf_data_change` 待修复记录列表；只读。"""
        return [item.to_dict() for item in changes.pending_changes(get_conn())]

    def pending_change_count(self, conn: sqlite3.Connection | None = None) -> int:
        """待派生修复的历史变化条数；只读 `etf_data_change`。"""
        row = (conn or get_conn()).execute(
            "SELECT COUNT(*) FROM etf_data_change WHERE status='pending'"
        ).fetchone()
        return int(row[0] or 0)

    def data_self_check(self, limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]:
        """只读运行 ETF 原始数据与派生口径自检，返回结构化报告 dict。"""
        return quality.run_self_check(
            get_conn(), limit=limit, include_theme_growth=include_theme_growth
        ).to_dict()

    def data_repair_plan(self) -> dict[str, Any]:
        """运行自检并返回派生数据修复建议 `{required, start, reasons, report...}`；只读。"""
        report = quality.run_self_check(get_conn())
        plan = quality.suggest_repair_plan(report)
        return {**plan, "report": report.to_dict()}

    def data_quality_report(self, limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]:
        """自检报告 + 修复计划的运维形状（只读），与 Ops 页 `/api/ops/quality` wire 一致。

        返回 `{**report.to_dict(), "repair_plan": suggest_repair_plan(report)}`。
        """
        report = quality.run_self_check(
            get_conn(), limit=limit, include_theme_growth=include_theme_growth
        )
        return {**report.to_dict(), "repair_plan": quality.suggest_repair_plan(report)}

    # ---- Writer（唯一写入口） ----

    def mark_data_changes_repaired(self, ids: list[int], repaired_until: str) -> int:
        """把已重算完成的待修复历史变化标记为 repaired；返回标记条数。"""
        return changes.mark_repaired(get_conn(), ids, repaired_until)

    def sync_derived_revisions(self, repaired_until: str) -> dict[str, Any]:
        """记录派生数据已同步到当前 qfq/份额/分类版本；写派生版本标记。"""
        return changes.mark_derived_synced(get_conn(), repaired_until).to_dict()
