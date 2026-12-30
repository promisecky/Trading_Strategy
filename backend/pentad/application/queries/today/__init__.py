"""今日页读模型子包：把 snapshot / official 拆成独立 section。

目录结构：
- common.py：服务端时间、交易日与固定调仓日历字段；
- status.py：交易时段、行情模式与快照采样状态；
- macro.py：宏观广度/沪深300 section；
- rankings.py：进攻/防御排名 section；
- allweather.py：最新正式记录与今日策略视图；
- segment.py：最近换仓区间统计。

调用规范（模块边界守则）：本包的依赖只能通过 `TodaySections(readers)` 注入，
`Readers` 由 `app/composition.py` 用 finance 各包工厂装配；包内任何函数不得
自行调用 `get_*_reader()`。每个 section 都带 `source` 与 `as_of`，前端据此展示时间语义：
- macro/rankings 优先盘中 snapshot，缺失时回退最近正式事实；
- strategy / pure_attack.strategy 在交易时段读取定时任务物化的 allweather_preview /
  pure_attack_preview 快照；无快照或已结算时由 official 回退；
- official / pure_attack.official 永远来自最近一次正式记录（盘中不变，供当前持仓与策略正式回退共用）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.application.queries.today import allweather as _allweather
from pentad.application.queries.today import common as _common
from pentad.application.queries.today import macro as _macro
from pentad.application.queries.today import rankings as _rankings
from pentad.application.queries.today import segment as _segment
from pentad.application.queries.today import status as _status


class TodaySections:
    """今日页各只读 section 的注入式入口（严格只读，不写表、不计算 preview）。

    输入：composition 装配的 `Readers`；输出：与既有 `/api/today`、`/api/today/context`
    wire 字段完全一致的 section dict。失败降级语义由各 section 函数保持
    （空库返回占位、缺快照回退 official）。
    """

    def __init__(self, readers: Readers) -> None:
        self._readers = readers

    def rebalance_calendar(self, today: str) -> dict[str, Any]:
        """今日调仓/建仓节点与下一节点（Today 页迷你日历唯一数据源）。"""
        return _common.rebalance_calendar(self._readers, today)

    def status(self, now: datetime | None = None) -> dict[str, Any]:
        """时段、行情模式、正式/快照日期与采样状态。"""
        return _status.status(self._readers, now=now)

    def macro(self, now: datetime | None = None) -> dict[str, Any]:
        """宏观广度/沪深300 section（盘中快照优先，缺失回退 settled/carried）。"""
        return _macro.macro(self._readers, now=now)

    def rankings(self, now: datetime | None = None) -> dict[str, Any]:
        """进攻/防御排名 section（读时补持仓/入选标记）。"""
        return _rankings.rankings(self._readers, now=now)

    def official(self, now: datetime | None = None) -> dict[str, Any]:
        """最新已落库全天候正式记录 section。"""
        return _allweather.official(self._readers, now=now)

    def strategy(self, now: datetime | None = None) -> dict[str, Any]:
        """今日全天候策略视图（preview payload 或 official 指令）。"""
        return _allweather.strategy(self._readers, now=now)

    def pure_attack_official(self, now: datetime | None = None) -> dict[str, Any]:
        """最新已落库纯进攻正式记录 section。"""
        return _allweather.pure_attack_official(self._readers, now=now)

    def pure_attack_strategy(self, now: datetime | None = None) -> dict[str, Any]:
        """今日纯进攻策略视图。"""
        return _allweather.pure_attack_strategy(self._readers, now=now)

    def pure_defense_official(self, now: datetime | None = None) -> dict[str, Any]:
        """最新已落库纯防守正式记录 section。"""
        return _allweather.pure_defense_official(self._readers, now=now)

    def pure_defense_strategy(self, now: datetime | None = None) -> dict[str, Any]:
        """今日纯防守策略视图。"""
        return _allweather.pure_defense_strategy(self._readers, now=now)

    def attack_cash_official(self, now: datetime | None = None) -> dict[str, Any]:
        """最新已落库牛攻熊空正式记录 section。"""
        return _allweather.attack_cash_official(self._readers, now=now)

    def attack_cash_strategy(self, now: datetime | None = None) -> dict[str, Any]:
        """今日牛攻熊空策略视图。"""
        return _allweather.attack_cash_strategy(self._readers, now=now)

    def segment(self, now: datetime | None = None) -> dict[str, Any]:
        """全天候最近换仓区间统计（只读官方表）。"""
        return _segment.segment(now=now)

    def pure_attack_segment(self, now: datetime | None = None) -> dict[str, Any]:
        """纯进攻最近换仓区间统计。"""
        return _segment.pure_attack_segment(now=now)

    def pure_defense_segment(self, now: datetime | None = None) -> dict[str, Any]:
        """纯防守最近换仓区间统计。"""
        return _segment.pure_defense_segment(now=now)

    def attack_cash_segment(self, now: datetime | None = None) -> dict[str, Any]:
        """牛攻熊空最近换仓区间统计。"""
        return _segment.attack_cash_segment(now=now)


__all__ = ["TodaySections"]
