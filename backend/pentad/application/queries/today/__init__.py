"""今日页读模型子包：把 snapshot / official 拆成独立 section。

目录结构：
- common.py：服务端时间、交易日与固定调仓日历字段；
- status.py：交易时段、行情模式与快照采样状态；
- macro.py：宏观广度/沪深300 section；
- rankings.py：进攻/防御排名 section；
- allweather.py：最新正式记录与今日策略视图；
- segment.py：最近换仓区间统计。

每个 section 都带 `source` 与 `as_of`，前端据此展示时间语义：
- macro/rankings 优先盘中 snapshot，缺失时回退最近正式事实；
- strategy / pure_attack.strategy 在交易时段读取定时任务物化的 allweather_preview /
  pure_attack_preview 快照；无快照或已结算时由 official 回退；
- official / pure_attack.official 永远来自最近一次正式记录（盘中不变，供当前持仓与策略正式回退共用）。
"""

from __future__ import annotations

from pentad.application.queries.today.allweather import (
    attack_cash_official,
    attack_cash_strategy,
    official,
    pure_attack_official,
    pure_attack_strategy,
    pure_defense_official,
    pure_defense_strategy,
    strategy,
)
from pentad.application.queries.today.common import rebalance_calendar
from pentad.application.queries.today.macro import macro
from pentad.application.queries.today.rankings import rankings
from pentad.application.queries.today.segment import (
    attack_cash_segment,
    pure_attack_segment,
    pure_defense_segment,
    segment,
)
from pentad.application.queries.today.status import status

__all__ = [
    "macro",
    "official",
    "attack_cash_official",
    "attack_cash_segment",
    "attack_cash_strategy",
    "pure_attack_official",
    "pure_attack_segment",
    "pure_attack_strategy",
    "pure_defense_official",
    "pure_defense_segment",
    "pure_defense_strategy",
    "rankings",
    "rebalance_calendar",
    "segment",
    "status",
    "strategy",
]
