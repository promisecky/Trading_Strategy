"""今日页聚合读模型：以两个只读 section 接口组织全部页面数据。

- `overview`：60 秒刷新节奏的实时总览，组合时间状态、调仓日历、宏观、全天候与
  纯进攻策略视图/最新正式记录/换仓情况；调仓日历字段只在这里出现一次。
- `context`：60 秒刷新节奏的策略依据上下文，组合进攻/防御排名与最近换仓区间统计
  （全天候 `segment` 与纯进攻 `pure_attack.segment` 各自独立）。

两个方法都只读数据库与已物化快照，不计算 preview、不写任何表。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries import today as today_query
from pentad.application.queries import today_rebalance


def overview(now: datetime | None = None) -> dict[str, Any]:
    """返回今日页实时总览 section 聚合（只读）。

    聚合内容：`status`（时段与模式）、`calendar`（今日调仓节点与下一节点）、
    `macro`、`strategy`（仅携带 preview payload 或 official 指令）、`official`
    （最新正式记录，同时供当前持仓与策略正式回退使用）、`rebalance`（换仓情况），
    以及 `pure_attack`（纯进攻策略视图、最新正式记录与换仓情况，读取 strategy_* 表）。
    失败时由各子查询按既有降级语义返回空 section；不写数据库、不触发计算。
    """
    moment = now or datetime.now()
    today = moment.date().isoformat()
    calendar = today_query.rebalance_calendar(today)
    return {
        "status": today_query.status(now=moment),
        "calendar": calendar,
        "macro": today_query.macro(now=moment),
        "strategy": today_query.strategy(now=moment),
        "official": today_query.official(now=moment),
        "rebalance": today_rebalance.rebalance(
            now=moment,
            calendar_fields=calendar,
        ),
        "pure_attack": {
            "strategy": today_query.pure_attack_strategy(now=moment),
            "official": today_query.pure_attack_official(now=moment),
            "rebalance": today_rebalance.pure_attack_rebalance(
                now=moment,
                calendar_fields=calendar,
            ),
        },
        "pure_defense": {
            "strategy": today_query.pure_defense_strategy(now=moment),
            "official": today_query.pure_defense_official(now=moment),
            "rebalance": today_rebalance.pure_defense_rebalance(
                now=moment,
                calendar_fields=calendar,
            ),
        },
        "attack_cash": {
            "strategy": today_query.attack_cash_strategy(now=moment),
            "official": today_query.attack_cash_official(now=moment),
            "rebalance": today_rebalance.attack_cash_rebalance(
                now=moment,
                calendar_fields=calendar,
            ),
        },
    }


def context(now: datetime | None = None) -> dict[str, Any]:
    """返回策略依据上下文（只读）：排名快照，以及全天候/纯进攻各自最近区间统计。

    与实时总览同为 60 秒刷新节奏（排名快照按 60 秒同批生成，区间统计随正式数据更新），
    单独成接口以隔离大体积排名/区间数据；纯进攻区间独立放在 `pure_attack.segment`，
    不写数据库、不计算 preview。
    """
    moment = now or datetime.now()
    return {
        "rankings": today_query.rankings(now=moment),
        "segment": today_query.segment(now=moment),
        "pure_attack": {
            "segment": today_query.pure_attack_segment(now=moment),
        },
        "pure_defense": {
            "segment": today_query.pure_defense_segment(now=moment),
        },
        "attack_cash": {
            "segment": today_query.attack_cash_segment(now=moment),
        },
    }
