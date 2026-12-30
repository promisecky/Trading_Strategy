"""排名事实服务：构建 ranking_daily / ranking_run / ranking_detail_daily。"""

from __future__ import annotations

from typing import Any

from pentad.core.db import get_conn
from pentad.finance.rankings import build
from pentad.finance.rankings import factors as factor_store


class RankingService:
    def build_day(self, day: str) -> dict[str, Any]:
        """单日排名构建（盘后/盘中单日路径）；区间批量重建走 build_range。"""
        return build.build_day(get_conn(), day)

    def build_range(
        self,
        start: str,
        end: str,
        strategies: tuple[str, ...] = ("attack", "defense"),
    ) -> dict[str, Any]:
        """区间每日排名重建（NumPy 排名任务）。"""
        from pentad.finance.rankings.numpy_tasks import run_rankings_numpy

        return run_rankings_numpy(get_conn(), start, end, strategies)

    def factors(self, strategy: str, day: str) -> dict[str, Any] | None:
        return factor_store.get(get_conn(), strategy, day)

    def build_intraday(
        self,
        conn: Any,
        day: str,
        live_quotes: dict[str, Any],
        macro: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """盘中排名计算（不落库）：委托 `build.build_intraday_rankings`，口径与其完全一致。"""
        return build.build_intraday_rankings(conn, day, live_quotes, macro=macro)

    def annotate_rows(
        self,
        strategy: str,
        rows: list[dict[str, Any]],
        held_weights: dict[str, float],
    ) -> list[dict[str, Any]]:
        """读时给排名行补持仓/入选标记（纯计算）：委托 `build.annotate_rows`。"""
        return build.annotate_rows(strategy, rows, held_weights)
