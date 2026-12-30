"""今日数据服务实现：把 repo/store/settled/intraday 适配为 TodayReader/TodayWriter。

分层位置：本模块是 today 子包内部唯一的装配点，只做薄委托（调用既有函数，不复制
任何计算逻辑）；上层一律通过 `today/api.py` 的 Protocol 访问。写入路径保持唯一：
快照只由盘中定时任务经 `TodayWriter` 落库，读模型只经 `TodayReader`。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from pentad.finance.today.data import repo as today_repo
from pentad.finance.today.data.store import save_snapshot as _save_snapshot
from pentad.finance.today.sampling import intraday
from pentad.finance.today.view import settled


class TodayService:
    """实现 `today/api.py` 的 TodayReader / TodayWriter；进程内单例。"""

    # ---- TodayReader（只读） ----

    def latest_snapshot(
        self,
        conn: sqlite3.Connection,
        kind: str,
        trade_date: str | None = None,
    ) -> dict[str, Any] | None:
        """最新一份 today_snapshot；委托 `data/repo.latest`，只读。"""
        return today_repo.latest(conn, kind, trade_date)

    def day_series(
        self,
        conn: sqlite3.Connection,
        kind: str,
        trade_date: str,
    ) -> list[dict[str, Any]]:
        """某日全部快照（时间正序）；委托 `data/repo.day_series`，只读。"""
        return today_repo.day_series(conn, kind, trade_date)

    def intraday_snapshot(
        self,
        conn: sqlite3.Connection,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """盘中宏观快照（read_only 路径）：委托 `sampling/intraday.snapshot`，
        不触发抓取、不落库。"""
        return intraday.snapshot(conn, now=now, read_only=True)

    def latest_ranking_day(self, conn: sqlite3.Connection) -> str | None:
        """最近一个已产出官方排名的信号日；委托 `view/settled`，只读。"""
        return settled.latest_ranking_day(conn)

    def latest_macro_day(self, conn: sqlite3.Connection) -> str | None:
        """最近一个已落库宏观事实的信号日；委托 `view/settled`，只读。"""
        return settled.latest_macro_day(conn)

    def settled_market(self, conn: sqlite3.Connection, day: str) -> dict[str, Any]:
        """从已落库事实派生某日宏观快照（与 today_snapshot 同形状）；只读。"""
        return settled.market(conn, day)

    def settled_rankings(self, conn: sqlite3.Connection, day: str) -> dict[str, Any]:
        """从已落库排名派生某日进攻/防御快照；只读。"""
        return settled.rankings(conn, day)

    def empty_market(self, day: str) -> dict[str, Any]:
        """空库占位宏观快照（不读盘中实时值）；纯构造，无副作用。"""
        return settled.empty_market(day)

    # ---- TodayWriter（落库） ----

    def compute_intraday(
        self,
        conn: sqlite3.Connection,
        now: datetime | None = None,
        force: bool = False,
        quotes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """抓取（或复用传入）现价并落一个盘中采样点；委托 `intraday.compute`，
        写 `fact_macro_intraday`。唯一写入方是盘中快照定时任务。"""
        return intraday.compute(conn, now=now, force=force, quotes=quotes)

    def save_snapshot(
        self,
        conn: sqlite3.Connection,
        kind: str,
        trade_date: str,
        snapshot_at: str,
        payload: dict[str, Any],
        generated_at: str | None = None,
    ) -> None:
        """写入一份压缩 JSON 快照到 `today_snapshot`；委托 `data/store.save_snapshot`。
        唯一调用方是盘中快照任务（经 TaskRunner 串行）。"""
        _save_snapshot(
            conn, kind, trade_date, snapshot_at, payload, generated_at=generated_at
        )
