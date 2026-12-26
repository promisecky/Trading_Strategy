"""事实数据模块的对外接口。

MarketDataAPI 负责 L1 原始行情（ETF 清单/K线/份额/指数/复权/实时行情）；
macro/rankings 子接口在后续 Phase 加入。其他模块不得直接 import marketdata 内部实现。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class MarketDataAPI(Protocol):
    """L1 原始行情接口。"""

    def active_codes(self) -> list[str]: ...

    def all_codes(self) -> list[str]: ...

    def refresh_universe(self) -> dict[str, Any]: ...

    def missing_codes(self, day: str) -> list[str]: ...

    def ensure_daily(
        self, day: str, codes: Sequence[str] | None = None
    ) -> dict[str, Any]: ...

    def backfill_daily_full(self) -> dict[str, Any]: ...

    def backfill_daily_incremental(self, cutoff: str) -> dict[str, Any]: ...

    def ensure_index(self, day: str) -> dict[str, Any]: ...

    def backfill_index(self) -> dict[str, Any]: ...

    def ensure_shares(self, day: str, recent_days: int = 4) -> dict[str, Any]: ...

    def backfill_shares_range(self, end: str, recent_days: int = 0) -> dict[str, Any]: ...

    def detect_share_conversions(self, since: str | None = None) -> dict[str, Any]: ...

    def final_bar_ready(self, now: Any = None) -> bool: ...

    def daily_latest(self) -> str | None: ...

    def audit_adjustments(self) -> dict[str, Any]: ...

    def quotes(
        self, codes: Sequence[str], timeout: float | None = None
    ) -> dict[str, dict[str, Any]]: ...

    def is_trading_time(self, now: Any = None) -> bool: ...

    def qfq_revision(self) -> str: ...

    def sync_static_etf_categories(self) -> dict[str, Any]:
        """为缺失分类/暴露的 ETF 播种代码库默认值；不覆盖已有编辑。"""
        ...

    def save_category_association(self, payload: dict[str, Any]) -> dict[str, Any]:
        """新增/修改单只 ETF 的分类、主行业、板块与暴露；变更有派生修复日志。"""
        ...

    def delete_category_association(self, code: str) -> dict[str, Any]:
        """移除单只 ETF 的分类与暴露关联；成功递增分类版本并写修复日志。"""
        ...

    def save_industry_exposures(self, code: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        """整体替换行业主题 ETF 的多行业暴露（合计 100%，主行业最大）。"""
        ...

    def create_category_option(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """新增分类/行业/板块下拉元数据选项（只写元数据表）。"""
        ...

    def update_category_option(
        self, kind: str, value: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """修改下拉选项标签/描述/排序/分类开关；value 不可改名。"""
        ...

    def delete_category_option(self, kind: str, value: str) -> dict[str, Any]:
        """删除未被引用的下拉选项；仍被引用时抛 ValueError。"""
        ...

    def set_board_industries(self, board: str, industries: list[str]) -> dict[str, Any]:
        """替换板块关联行业；有变化时递增分类版本并写派生修复日志。"""
        ...

    def data_self_check(self, limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]: ...

    def pending_data_changes(self) -> list[dict[str, Any]]: ...

    def mark_data_changes_repaired(self, ids: list[int], repaired_until: str) -> int: ...

    def sync_derived_revisions(self, repaired_until: str) -> dict[str, Any]: ...

    def share_scale_revision(self) -> str: ...

    def data_repair_plan(self) -> dict[str, Any]: ...


_API: MarketDataAPI | None = None


def get_market_api() -> MarketDataAPI:
    global _API
    if _API is None:
        from pentad.finance.marketdata.service import MarketDataService

        _API = MarketDataService()
    return _API


class MacroAPI(Protocol):
    """L2 宏观事实接口。"""

    def rebuild(self, start: str, end: str | None = None) -> dict[str, Any]: ...

    def rebuild_breadth(self, day: str) -> dict[str, Any]: ...

    def backfill_up_ratio_ma10(self) -> dict[str, Any]: ...

    def history(self) -> list[dict[str, Any]]: ...

    def regime(self, below_ma250: Any, breadth: Any, threshold: Any) -> str | None: ...


_MACRO_API: MacroAPI | None = None


def get_macro_api() -> MacroAPI:
    global _MACRO_API
    if _MACRO_API is None:
        from pentad.finance.macro.service import MacroService

        _MACRO_API = MacroService()
    return _MACRO_API


class RankingAPI(Protocol):
    """L4 每日排名接口。"""

    def build_day(self, day: str) -> dict[str, Any]: ...

    def build_range(
        self,
        start: str,
        end: str,
        strategies: tuple[str, ...] = ("attack", "defense"),
    ) -> dict[str, Any]: ...

    def factors(self, strategy: str, day: str) -> dict[str, Any] | None: ...


_RANKING_API: RankingAPI | None = None


def get_ranking_api() -> RankingAPI:
    global _RANKING_API
    if _RANKING_API is None:
        from pentad.finance.rankings.service import RankingService

        _RANKING_API = RankingService()
    return _RANKING_API


