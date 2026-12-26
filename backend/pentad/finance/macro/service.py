"""宏观事实服务：重建 fact_macro_daily / 拆分事实并读取单日状态。"""

from __future__ import annotations

from typing import Any

from pentad.core.db import get_conn
from pentad.finance.data import store as analytics_repo
from pentad.finance.macro import build, history, regime, snapshot


class MacroService:
    def rebuild(self, start: str, end: str | None = None) -> dict[str, Any]:
        """重建区间宏观事实与客观份额拆分事实（日度+滚动+事件明细）。

        统一走 NumPy 宏观任务（与旧实现同口径）；只写 fact_macro_* 表，不触碰
        排名/全天候/原始表。份额拆分事实依赖已完成的 etf_share_scale 甄别。
        """
        from pentad.finance.macro.numpy_task import rebuild_macro_numpy

        conn = get_conn()
        return rebuild_macro_numpy(conn, start=start, end=end)

    def rebuild_breadth(self, day: str) -> dict[str, Any]:
        """物化某日的 fact_macro_breadth（读取 API 保持只读）。"""
        conn = get_conn()
        macro = analytics_repo.get_macro(conn, day)
        if macro is None:
            return {"rows": 0}
        payload = snapshot.build_snapshot(conn, day, macro)
        rows = payload.get("etfs") or []
        return {"rows": analytics_repo.replace_macro_breadth(conn, day, rows)}

    def backfill_up_ratio_ma10(self) -> dict[str, Any]:
        return build.backfill_up_ratio_ma10(get_conn())

    def history(self) -> list[dict[str, Any]]:
        return history.macro_history(get_conn())

    def regime(self, below_ma250: Any, breadth: Any, threshold: Any) -> str | None:
        return regime.macro_regime(below_ma250, breadth, threshold)
