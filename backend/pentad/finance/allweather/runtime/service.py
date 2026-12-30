"""全天候服务：历史回填、单日落库与官方记录只读读取。

实现 `allweather/api.py` 的 AllWeatherReader / AllWeatherWriter；写路径全部经
`runtime/pipeline.py`，读路径经 `runtime/official.py` 与 `data/store.py` 只读函数。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.allweather.data import store as aw_store
from pentad.finance.allweather.runtime import official, pipeline, preview
from pentad.finance.allweather.runtime.preview import PreviewRequest, PreviewResult


class AllWeatherService:
    def run(self, start: str, end: str | None = None, reset: bool = False) -> dict[str, Any]:
        return pipeline.run_allweather(get_conn(), start=start, end=end, reset=reset)

    def run_day_if_stale(self, day: str) -> dict[str, Any]:
        return pipeline.run_day_if_stale(get_conn(), day)

    def preview(self, request: PreviewRequest) -> PreviewResult:
        return preview.build_today_preview(get_conn(), request)

    def latest_official(self, day: str | None = None) -> dict[str, Any] | None:
        return official.latest_official(get_conn(), day)

    def latest_rebalance(self, day: str | None = None) -> dict[str, Any] | None:
        return official.latest_rebalance(get_conn(), day)

    def latest_strategy_official(
        self,
        strategy: str,
        day: str | None = None,
    ) -> dict[str, Any] | None:
        """读取伴生策略最新正式记录；只读，无记录返回 None。"""
        return official.latest_strategy_official(get_conn(), strategy, day)

    def latest_strategy_rebalance(
        self,
        strategy: str,
        day: str | None = None,
    ) -> dict[str, Any] | None:
        """读取伴生策略最近一次实际换仓记录；只读，无记录返回 None。"""
        return official.latest_strategy_rebalance(get_conn(), strategy, day)

    def latest_fact_date(self, conn: sqlite3.Connection) -> str | None:
        """已结算事实允许的最新全天候日；委托 `store.latest_fact_date`，只读。"""
        return aw_store.latest_fact_date(conn)

    def history_revision(self, conn: sqlite3.Connection) -> str | None:
        """官方历史修订号；委托 `store.history_revision`，只读。"""
        return aw_store.history_revision(conn)
