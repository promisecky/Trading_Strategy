"""伴生策略（纯进攻 / 纯防守 / 牛攻熊空）的区间重建任务。

与全天候共享 BatchFactsRepository 预加载思路，但不改变全天候主流程的业务规则。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.data.store import (
    PEER_STRATEGIES,
    delete_strategy_range,
    ensure_schema,
    save_strategy_results,
)
from pentad.finance.allweather.engine.models import DayResult
from pentad.finance.allweather.numpy_tasks.facts import BatchFactsRepository
from pentad.finance.allweather.runtime.peers import prepare_peer_state, step_peer_day


def run_peer_range_numpy(
    conn: sqlite3.Connection,
    days: list[str] | tuple[str, ...],
    *,
    reset: bool,
    first_engine_day: str,
    base_facts: FactsRepository,
    verbose: bool = False,
) -> dict[str, Any]:
    """为给定交易日区间同步重建 pure_attack / pure_defense / attack_cash 三个伴生策略。

    前置条件：``days`` 与全天候本轮实际处理的交易日一致；各策略在 ``days[0]`` 前
    必须有断点（或从首日冷启动）。副作用：只写 ``strategy_*`` 表；reset=True 时
    先删除区间内该策略旧行。失败抛 AllWeatherDataError，不修改全天候表。
    """
    ensure_schema(conn)
    if not days:
        return {}
    calendar = base_facts.calendar
    first_day, last_day = days[0], days[-1]
    initial_overlay_exposure = base_facts.overlay_exposure_for_day(first_day)
    summary: dict[str, Any] = {}
    for strategy in PEER_STRATEGIES:
        if reset:
            delete_strategy_range(conn, strategy, first_day, last_day)
        state = prepare_peer_state(
            conn,
            strategy,
            first_day,
            first_engine_day,
            calendar,
            initial_overlay_exposure,
        )
        facts = BatchFactsRepository(
            conn,
            first_day,
            last_day,
            base=base_facts,
            extra_codes={holding.code for holding in state.holdings},
        )
        results: list[DayResult] = []
        for index, day in enumerate(days, 1):
            day_facts = facts.load_day(day, state)
            result, state = step_peer_day(state, day_facts, strategy)
            results.append(result)
            if verbose and (index % 500 == 0 or index == len(days)):
                print(
                    f"[PEER-{strategy.upper()}] {index}/{len(days)} {day} "
                    f"state={result.state} nav={result.nav:.6f}",
                    flush=True,
                )
        save_strategy_results(conn, strategy, results, ALLWEATHER_RULE_VERSION)
        last = results[-1]
        summary[strategy] = {
            "days": len(results),
            "rebalances": sum(1 for item in results if item.is_rebalance),
            "last_date": last.date,
            "last_state": last.state,
            "last_nav": last.nav,
        }
    return summary


__all__ = ["run_peer_range_numpy"]
