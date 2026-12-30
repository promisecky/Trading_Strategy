"""今日页聚合读模型：以两个只读 section 接口组织全部页面数据。

- `overview`：60 秒刷新节奏的实时总览，组合时间状态、调仓日历、宏观、全天候与
  纯进攻策略视图/最新正式记录/换仓情况；调仓日历字段只在这里出现一次。
- `context`：60 秒刷新节奏的策略依据上下文，组合进攻/防御排名与最近换仓区间统计
  （全天候 `segment` 与纯进攻 `pure_attack.segment` 各自独立）。

调用规范：本模块是注入式类 `TodayOverviewQueries(readers)`，`Readers` 由
`composition.build_readers()` 装配；模块内不再调用任何 finance 工厂。
两个方法都只读数据库与已物化快照，不计算 preview、不写任何表。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries import today_rebalance
from pentad.application.queries.readers import Readers
from pentad.application.queries.today import TodaySections


class TodayOverviewQueries:
    """今日页两个只读聚合接口（`/api/today` 与 `/api/today/context`）的入口。

    输入：composition 注入的 `Readers`；输出：wire 形状与既有接口完全一致。
    失败降级：各子 section 保持既有语义（空库占位、缺快照回退 official）。
    """

    def __init__(self, readers: Readers) -> None:
        self._readers = readers
        self._sections = TodaySections(readers)

    def overview(self, now: datetime | None = None) -> dict[str, Any]:
        """返回今日页实时总览 section 聚合（只读）。

        聚合内容：`status`（时段与模式）、`calendar`（今日调仓节点与下一节点）、
        `macro`、`strategy`（仅携带 preview payload 或 official 指令）、`official`
        （最新正式记录，同时供当前持仓与策略正式回退使用）、`rebalance`（换仓情况），
        以及 `pure_attack`（纯进攻策略视图、最新正式记录与换仓情况，读取 strategy_* 表）。
        失败时由各子查询按既有降级语义返回空 section；不写数据库、不触发计算。
        """
        moment = now or datetime.now()
        today = moment.date().isoformat()
        readers = self._readers
        sections = self._sections
        calendar = sections.rebalance_calendar(today)
        return {
            "status": sections.status(now=moment),
            "calendar": calendar,
            "macro": sections.macro(now=moment),
            "strategy": sections.strategy(now=moment),
            "official": sections.official(now=moment),
            "rebalance": today_rebalance.rebalance(
                readers,
                now=moment,
                calendar_fields=calendar,
            ),
            "pure_attack": {
                "strategy": sections.pure_attack_strategy(now=moment),
                "official": sections.pure_attack_official(now=moment),
                "rebalance": today_rebalance.pure_attack_rebalance(
                    readers,
                    now=moment,
                    calendar_fields=calendar,
                ),
            },
            "pure_defense": {
                "strategy": sections.pure_defense_strategy(now=moment),
                "official": sections.pure_defense_official(now=moment),
                "rebalance": today_rebalance.pure_defense_rebalance(
                    readers,
                    now=moment,
                    calendar_fields=calendar,
                ),
            },
            "attack_cash": {
                "strategy": sections.attack_cash_strategy(now=moment),
                "official": sections.attack_cash_official(now=moment),
                "rebalance": today_rebalance.attack_cash_rebalance(
                    readers,
                    now=moment,
                    calendar_fields=calendar,
                ),
            },
        }

    def context(self, now: datetime | None = None) -> dict[str, Any]:
        """返回策略依据上下文（只读）：排名快照，以及全天候/纯进攻各自最近区间统计。

        与实时总览同为 60 秒刷新节奏（排名快照按 60 秒同批生成，区间统计随正式数据更新），
        单独成接口以隔离大体积排名/区间数据；纯进攻区间独立放在 `pure_attack.segment`，
        不写数据库、不计算 preview。
        """
        moment = now or datetime.now()
        sections = self._sections
        return {
            "rankings": sections.rankings(now=moment),
            "segment": sections.segment(now=moment),
            "pure_attack": {
                "segment": sections.pure_attack_segment(now=moment),
            },
            "pure_defense": {
                "segment": sections.pure_defense_segment(now=moment),
            },
            "attack_cash": {
                "segment": sections.attack_cash_segment(now=moment),
            },
        }
