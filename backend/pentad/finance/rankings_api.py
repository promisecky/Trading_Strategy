"""L4 每日排名模块对外接口（rankings 子包边界）。

分层位置：本文件是 rankings 的唯一对外边界；上层只依赖这里的 Protocol 与工厂函数，
不得 import `rankings.*` 内部实现。具体实现由 `rankings/service.py::RankingService`
提供，内部分派到 `build.py`（单日/盘中构建）、`numpy_tasks/`（区间批量重建）与
`factors.py`（因子明细读写缓存）。

读写拆分：
- `RankingReader`：只读查询与不落库的实时计算（盘中排名、行标注）；
- `RankingWriter`：写 `ranking_run` / `ranking_daily` / `ranking_detail_daily`；
- 不提供读写合并别名：上层必须按用途声明 Reader 或 Writer。

规则常量统一从本文件 re-export（`constants` / `split_risk` / `market_split_factor`），
上层与测试展示规则配置时不再 import `rankings.*` 内部路径；常量值与实现同源，不复制。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.rankings.constants import (
    ATTACK_RULE_VERSION,
    CORE_ANCHOR,
    DEFENSE_RULE_VERSION,
    ENTRY_EVERY,
    ENTRY_OFFSET,
    HOLD_BUFFER_RANK,
    HOLD_TOP,
    REBALANCE_EVERY,
    REBALANCE_OFFSET,
)
from pentad.finance.rankings.market_split_factor import (
    SPLIT_MARKET_PENALTY_CAP,
    SPLIT_MARKET_PENALTY_PER_ETF,
    SPLIT_MARKET_WINDOW_DAYS,
)
from pentad.finance.rankings.split_risk import (
    BOARD_SPLIT_PENALTY,
    SPLIT_ACTIVE_DAYS,
    SPLIT_BATCH_MIN_INDUSTRIES,
    SPLIT_BATCH_WINDOW,
    SPLIT_EXPOSURE_THRESHOLD,
    SPLIT_HIGH_MIN_BARS,
    SPLIT_HOT_R60,
    SPLIT_INDUSTRY_PENALTY,
    SPLIT_MIN_R60_BARS,
    SPLIT_NEAR_HIGH_DD,
)

__all__ = [
    "ATTACK_RULE_VERSION",
    "BOARD_SPLIT_PENALTY",
    "CORE_ANCHOR",
    "DEFENSE_RULE_VERSION",
    "ENTRY_EVERY",
    "ENTRY_OFFSET",
    "HOLD_BUFFER_RANK",
    "HOLD_TOP",
    "RankingReader",
    "RankingWriter",
    "REBALANCE_EVERY",
    "REBALANCE_OFFSET",
    "SPLIT_ACTIVE_DAYS",
    "SPLIT_BATCH_MIN_INDUSTRIES",
    "SPLIT_BATCH_WINDOW",
    "SPLIT_EXPOSURE_THRESHOLD",
    "SPLIT_HIGH_MIN_BARS",
    "SPLIT_HOT_R60",
    "SPLIT_INDUSTRY_PENALTY",
    "SPLIT_MARKET_PENALTY_CAP",
    "SPLIT_MARKET_PENALTY_PER_ETF",
    "SPLIT_MARKET_WINDOW_DAYS",
    "SPLIT_MIN_R60_BARS",
    "SPLIT_NEAR_HIGH_DD",
    "get_ranking_reader",
    "get_ranking_writer",
]


class RankingReader(Protocol):
    """L4 排名只读接口：不写排名表；盘中计算返回 payload 由调用方决定是否落快照。"""

    def factors(self, strategy: str, day: str) -> dict[str, Any] | None:
        """某策略某日的因子明细（`ranking_detail_daily` 解压 JSON）；无记录返回 None。"""
        ...

    def build_intraday(
        self,
        conn: Any,
        day: str,
        live_quotes: dict[str, Any],
        macro: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """用同批实时行情计算盘中进攻/防御排名（不落库）：返回 (attack, defense)
        与 settled 快照同形状的 payload；供盘中快照任务写入 today_snapshot。"""
        ...

    def annotate_rows(
        self,
        strategy: str,
        rows: list[dict[str, Any]],
        held_weights: dict[str, float],
    ) -> list[dict[str, Any]]:
        """读时给排名行补持仓/入选标记（纯计算，不改库）；返回新列表。"""
        ...


class RankingWriter(Protocol):
    """L4 排名官方落库接口：只写 `ranking_*` 三表。"""

    def build_day(self, day: str) -> dict[str, Any]:
        """单日官方排名构建（盘后路径）；写 `ranking_run/daily/detail_daily`，
        返回行数与状态摘要；数据不足时写入空槽位而非抛错。"""
        ...

    def build_range(
        self,
        start: str,
        end: str,
        strategies: tuple[str, ...] = ("attack", "defense"),
    ) -> dict[str, Any]:
        """区间每日排名重建（NumPy 排名任务，唯一批量写入口）；覆盖区间内全部交易日，
        返回逐策略构建摘要。"""
        ...


# 进程内单例：Reader/Writer 共用同一个 RankingService 实例，保证官方表写入口唯一。
if TYPE_CHECKING:
    from pentad.finance.rankings.service import RankingService

_SERVICE: RankingService | None = None


def _service() -> RankingService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.rankings.service import RankingService

        _SERVICE = RankingService()
    return _SERVICE


def get_ranking_reader() -> RankingReader:
    """返回 L4 只读接口（进程内单例）。"""
    return _service()


def get_ranking_writer() -> RankingWriter:
    """返回 L4 官方落库接口（与 Reader 同一单例）；仅结算/重建等写入用例使用。"""
    return _service()
