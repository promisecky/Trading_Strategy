"""全天候模块对外接口（应用层与 runtime 实现之间的 Protocol 边界）。

上层（application / API / scheduler）只依赖本文件的 Protocol 与工厂函数；
具体实现由 `runtime/service.py::AllWeatherService` 提供，并在 runtime 内部分派到：
- `runtime/pipeline.py`：历史重建与盘后单日官方落库；
- `runtime/preview/`：盘中只读预估（复用同一个 `step_day`，不写官方表）；
- `runtime/official.py`：正式日度记录读取。

读写拆分（Backend code style SOP §5）：
- `AllWeatherReader`：只读查询与不落库的实时计算（盘中 preview 复用官方 `step_day`
  但不写任何官方表）；今日页/记录页等读模型只依赖它；
- `AllWeatherWriter`：写 `allweather_*` / `strategy_*` 官方表的重建与盘后确认，
  仅经结算/重建链路（TaskRunner 串行）调用；
- 不提供读写合并别名：上层必须按用途声明 Reader 或 Writer。

本文件同时 re-export 伴生策略常量（`PURE_ATTACK` / `PURE_DEFENSE` / `ATTACK_CASH` /
`PEER_STRATEGIES`）、规则版本 `ALLWEATHER_RULE_VERSION`、原因文案纯函数 `reason_text`
与轮动日历纯函数（`is_rebalance_node` / `is_entry_node` / `next_rebalance_node` /
`next_entry_node` / `trading_days_between`），上层不再 import `allweather.data.store`、
`allweather.reasons`、`allweather.engine.calendar` 等内部路径。
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.data.store import (
    ATTACK_CASH,
    PEER_STRATEGIES,
    PURE_ATTACK,
    PURE_DEFENSE,
)
from pentad.finance.allweather.engine.calendar import (
    is_entry_node,
    is_rebalance_node,
    next_entry_node,
    next_rebalance_node,
    trading_days_between,
)
from pentad.finance.allweather.reasons import reason_text
from pentad.finance.allweather.runtime.preview import PreviewRequest, PreviewResult

__all__ = [
    "ALLWEATHER_RULE_VERSION",
    "ATTACK_CASH",
    "PEER_STRATEGIES",
    "PURE_ATTACK",
    "PURE_DEFENSE",
    "AllWeatherReader",
    "AllWeatherWriter",
    "PreviewRequest",
    "PreviewResult",
    "get_allweather_reader",
    "get_allweather_writer",
    "is_entry_node",
    "is_rebalance_node",
    "next_entry_node",
    "next_rebalance_node",
    "reason_text",
    "trading_days_between",
]


class AllWeatherReader(Protocol):
    """全天候只读接口：官方记录读取与不落库盘中预估；不写任何官方表。"""

    def preview(self, request: PreviewRequest) -> PreviewResult:
        """盘中只读预估单日：复用 `step_day`，不写官方 `allweather_*` 表。

        入参由外部快照经 `PreviewRequest.from_payloads(...)` 构造；返回强类型
        `PreviewResult`，需要 JSON 时由调用方显式调用 `to_dict()`。交易日历缺失或
        上一 checkpoint 缺失/不连续时返回 `blocked_*` 的 `PreviewResult`，不抛异常。
        实现落点 `runtime/preview/runner.py`。
        """
        ...

    def latest_official(self, day: str | None = None) -> dict[str, Any] | None:
        """只读返回截至 `day`（含）的最新一条正式记录（含持仓/收益明细）；无记录返回 None。"""
        ...

    def latest_rebalance(self, day: str | None = None) -> dict[str, Any] | None:
        """只读返回截至 `day`（含）最近一次实际换仓日（`is_rebalance=1`）的正式记录；无记录返回 None。"""
        ...

    def latest_strategy_official(
        self,
        strategy: str,
        day: str | None = None,
    ) -> dict[str, Any] | None:
        """只读返回截至 `day`（含）某伴生策略（`pure_attack|pure_defense|attack_cash`）最新正式记录。

        读取 `strategy_*` 四表并按 `strategy` 过滤，返回与 `latest_official` 相同形状的
        日度记录（状态、净值、持仓、PnL、交易与提示）；无记录返回 None，非法策略抛
        ValueError。仅供今日页等只读查询使用，不写任何表。
        """
        ...

    def latest_strategy_rebalance(
        self,
        strategy: str,
        day: str | None = None,
    ) -> dict[str, Any] | None:
        """只读返回截至 `day`（含）某伴生策略最近一次实际换仓日正式记录。

        读取 `strategy_*` 四表并按 `strategy` 过滤，返回形状与 `latest_rebalance`
        一致；无换仓记录返回 None，非法策略抛 ValueError。只读、不写任何表。
        """
        ...

    def latest_fact_date(self, conn: sqlite3.Connection) -> str | None:
        """已结算事实允许的最新全天候日（宏观/排名/日线覆盖水位）；只读，无数据 None。"""
        ...

    def history_revision(self, conn: sqlite3.Connection) -> str | None:
        """官方历史修订号：历史 state 行被重写时变化（普通新增日不变）；
        前端缓存失效判定用；只读。"""
        ...


class AllWeatherWriter(Protocol):
    """全天候官方落库接口：唯一写 `allweather_*` / `strategy_*` 的入口集合。"""

    def run(self, start: str, end: str | None = None, reset: bool = False) -> dict[str, Any]:
        """按交易日区间运行全天候 pipeline，并写入/更新官方日度表。

        - `start..end`：只处理区间内的交易日；
        - `reset=False`：从已有 checkpoint 之后增量续跑，不重算已有日期；
        - `reset=True`：先删除区间内旧记录再全量重算（区间结束日不得早于已有最新日）；
        - 同步重算 `pure_attack` / `pure_defense` / `attack_cash` 伴生策略；
        - 返回本次运行摘要（起止日、天数、调仓/blocked/degraded 计数与最新状态）。
        实现落点 `runtime/pipeline.py`；仅结算/重建用例（TaskRunner 串行）调用。
        """
        ...

    def run_day_if_stale(self, day: str) -> dict[str, Any]:
        """盘后官方确认单日，并覆盖写入当日官方日度表。

        要求 `day` 不早于已有最新日期、`facts.settled(day)` 已通过、且前一交易日
        checkpoint 连续；任一条件不满足时抛 `AllWeatherDataError`。返回当日
        `state / nav / is_rebalance / data_status` 摘要。
        """
        ...


# 进程内单例；首次调用时才导入具体实现，避免 finance 模块初始化顺序耦合。
if TYPE_CHECKING:
    from pentad.finance.allweather.runtime.service import AllWeatherService

_SERVICE: AllWeatherService | None = None


def _service() -> AllWeatherService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.allweather.runtime.service import AllWeatherService

        _SERVICE = AllWeatherService()
    return _SERVICE


def get_allweather_reader() -> AllWeatherReader:
    """返回全天候只读接口（进程内单例）；今日页/记录页读模型使用。"""
    return _service()


def get_allweather_writer() -> AllWeatherWriter:
    """返回全天候官方落库接口（与 Reader 同一单例）；仅结算/重建用例使用。"""
    return _service()
