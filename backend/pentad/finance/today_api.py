"""今日数据模块对外接口（today 子包边界）。

分层位置：本文件是 today 的唯一对外边界；上层（application 读模型 / 盘中快照用例 /
API router）只依赖这里的 Protocol、常量与工厂函数，不得再 import
`today/data/repo`、`today/data/store`、`today/sampling/intraday`、`today/view/settled`
等内部路径。具体实现由 `today/service.py::TodayService` 提供（薄委托到上述内部模块，
不复制任何计算逻辑）。

读写拆分（Backend code style SOP §5 写入路径唯一）：
- `TodayReader`：只读快照与已结算派生视图（`view/settled` 只读官方事实表，绝不
  读取/混入盘中实时值，绝不写表）；今日页各 section 只依赖它；
- `TodayWriter`：盘中 60 秒快照落库（`fact_macro_intraday` / `today_snapshot`），
  唯一调用方是定时盘中快照任务（经 TaskRunner 串行）；
- 不提供读写合并别名；本模块同时 re-export 快照 kind 常量与采样/保留参数。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.today.data.repo import (
    ATTACK_CASH_PREVIEW_KIND,
    PREVIEW_KIND,
    PURE_ATTACK_PREVIEW_KIND,
    PURE_DEFENSE_PREVIEW_KIND,
    RANKING_INTERVAL_SEC,
    RETENTION_DAYS,
)

__all__ = [
    "ATTACK_CASH_PREVIEW_KIND",
    "PREVIEW_KIND",
    "PURE_ATTACK_PREVIEW_KIND",
    "PURE_DEFENSE_PREVIEW_KIND",
    "RANKING_INTERVAL_SEC",
    "RETENTION_DAYS",
    "TodayReader",
    "TodayWriter",
    "get_today_reader",
    "get_today_writer",
]


class TodayReader(Protocol):
    """今日数据只读接口：只读 snapshot/官方事实表并派生页面形状，不写任何表。"""

    def latest_snapshot(
        self,
        conn: sqlite3.Connection,
        kind: str,
        trade_date: str | None = None,
    ) -> dict[str, Any] | None:
        """某 kind 的最新一份快照（含 trade_date/snapshot_at/payload/generated_at）；
        给 `trade_date` 时限定该日，否则全局最新；无快照返回 None。只读。"""
        ...

    def day_series(
        self,
        conn: sqlite3.Connection,
        kind: str,
        trade_date: str,
    ) -> list[dict[str, Any]]:
        """某日全部快照（时间正序），用于盘中判定跳变统计；单份损坏自动跳过；只读。"""
        ...

    def intraday_snapshot(
        self,
        conn: sqlite3.Connection,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """盘中宏观快照（只读路径）：读已落库采样点组装页面形状；
        不触发抓取、不写表；非交易日回退上一交易日走势。"""
        ...

    def latest_ranking_day(self, conn: sqlite3.Connection) -> str | None:
        """最近一个已产出官方排名（ranking_run status ok/empty）的信号日；只读。"""
        ...

    def latest_macro_day(self, conn: sqlite3.Connection) -> str | None:
        """最近一个已落库宏观事实（fact_macro_daily）的信号日；只读。"""
        ...

    def settled_market(self, conn: sqlite3.Connection, day: str) -> dict[str, Any]:
        """从已结算事实派生某日宏观快照（与 today_snapshot 同形状）；
        当日无事实时基于既有行返回占位，不读盘中值。只读。"""
        ...

    def settled_rankings(self, conn: sqlite3.Connection, day: str) -> dict[str, Any]:
        """从已结算排名派生某日 `{attack, defense}` 快照（无记录侧为 None）；只读。"""
        ...

    def empty_market(self, day: str) -> dict[str, Any]:
        """空库/无任何事实时的宏观占位快照（`live=False`，绝不读盘中值）；纯构造。"""
        ...


class TodayWriter(Protocol):
    """今日数据落库接口：只写 snapshot 表；仅供盘中快照定时任务调用。"""

    def compute_intraday(
        self,
        conn: sqlite3.Connection,
        now: datetime | None = None,
        force: bool = False,
        quotes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """计算并落一个盘中宏观采样点（写 `fact_macro_intraday`）。

        `quotes` 由快照编排层传入同批行情，避免重复抓取；None 时内部自行抓一次
        行情。同一采样周期内非 `force` 复用模块缓存。返回与 settled 视图同形状的
        实时状态；无阈值基准或无有效行情时返回占位状态且不写表。
        """
        ...

    def save_snapshot(
        self,
        conn: sqlite3.Connection,
        kind: str,
        trade_date: str,
        snapshot_at: str,
        payload: dict[str, Any],
        generated_at: str | None = None,
    ) -> None:
        """按 (trade_date, snapshot_at, kind) 覆盖写入压缩 JSON 快照（`today_snapshot`）。

        `kind` 必须取自本模块导出的常量集合；`payload` 为可 JSON 序列化 dict，
        形状即页面读到的 `payload` 字段。无返回值、不抛业务异常；写入只发生在
        盘中快照任务里。
        """
        ...


# 进程内单例：Reader/Writer 共用同一 TodayService 实例，保证快照写入路径唯一。
if TYPE_CHECKING:
    from pentad.finance.today.service import TodayService

_SERVICE: TodayService | None = None


def _service() -> TodayService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.today.service import TodayService

        _SERVICE = TodayService()
    return _SERVICE


def get_today_reader() -> TodayReader:
    """返回今日数据只读接口（进程内单例）；今日页各 section 读模型使用。"""
    return _service()


def get_today_writer() -> TodayWriter:
    """返回今日数据落库接口（与 Reader 同一单例）；仅盘中快照定时任务使用。"""
    return _service()
