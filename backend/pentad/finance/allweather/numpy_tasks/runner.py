"""全天候日度计算 NumPy 任务：批量装配事实 + 连续 step_day + 批量落库。

对外唯一入口：
- `run_allweather_numpy(conn, start=None, end=None, reset=False)`；
  业务规则仍复用纯引擎 `step_day`，只把逐日 SQL/逐日 commit 改为一次预加载 + 内存推进
  + 单事务批量写，输出字段与 `runtime/pipeline.run_allweather` 完全一致。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.data.store import ensure_schema, save_results, summary
from pentad.finance.allweather.engine.models import DayResult
from pentad.finance.allweather.engine.step import step_day
from pentad.finance.allweather.numpy_tasks.facts import BatchFactsRepository
from pentad.finance.allweather.runtime.pipeline import prepare_state, resolve_days


def run_allweather_numpy(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
    reset: bool = False,
    *,
    verbose: bool = True,
) -> dict[str, Any]:
    """批量运行全天候引擎并落库；返回本次运行摘要（同 pipeline.run_allweather）。"""
    ensure_schema(conn)
    base_facts = FactsRepository(conn)
    days, first_engine_day, latest = resolve_days(base_facts, start, end)
    requested_start, requested_end = days[0], days[-1]
    initial_overlay_exposure = base_facts.overlay_exposure_for_day(days[0])
    state = prepare_state(
        conn,
        days,
        first_engine_day,
        base_facts.calendar,
        reset,
        initial_overlay_exposure=initial_overlay_exposure,
    )
    if not days:
        return {
            "start": requested_start,
            "end": requested_end,
            "days": 0,
            "rebalances": 0,
            "blocked": 0,
            "degraded": 0,
            "message": "区间已是最新",
            "store": summary(conn),
        }

    facts = BatchFactsRepository(
        conn,
        days[0],
        days[-1],
        base=base_facts,
        extra_codes={holding.code for holding in state.holdings},
    )
    results: list[DayResult] = []
    rebalances = 0
    blocked = 0
    degraded = 0
    for index, day in enumerate(days, 1):
        day_facts = facts.load_day(day, state)
        result = step_day(state, day_facts)
        results.append(result)
        state = result.state_after
        rebalances += 1 if result.is_rebalance else 0
        blocked += 1 if result.data_status == "blocked" else 0
        degraded += 1 if result.data_status == "degraded" else 0
        if verbose and (index % 500 == 0 or index == len(days)):
            print(
                f"[ALLWEATHER-NUMPY] {index}/{len(days)} {day} "
                f"state={result.state} nav={result.nav:.6f} "
                f"rebalance={int(result.is_rebalance)} blocked={int(result.data_status == 'blocked')}",
                flush=True,
            )
    save_results(conn, results, ALLWEATHER_RULE_VERSION)
    from pentad.finance.allweather.numpy_tasks.peers import run_peer_range_numpy

    peers = run_peer_range_numpy(
        conn,
        days,
        reset=reset,
        first_engine_day=first_engine_day,
        base_facts=base_facts,
        verbose=verbose,
    )
    last = results[-1] if results else None
    return {
        "start": requested_start,
        "end": requested_end,
        "days": len(days),
        "rebalances": rebalances,
        "blocked": blocked,
        "degraded": degraded,
        "last_date": last.date if last else None,
        "last_state": last.state if last else state.state,
        "last_nav": last.nav if last else state.nav,
        "latest_fact_date": latest,
        "peers": peers,
        "store": summary(conn),
    }


__all__ = ["run_allweather_numpy"]
