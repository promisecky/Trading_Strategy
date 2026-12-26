"""全天候引擎主 pipeline：解析区间、加载事实、逐日 step_day、落库。

入口只有一个：
- `run_allweather(...)`：按交易日历遍历生成日度记录；
- `run_one_day(...)`：单日调试，不改变其余日期。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.data.facts import AllWeatherDataError, FactsRepository
from pentad.finance.allweather.data.store import (
    delete_range,
    ensure_schema,
    latest_date,
    load_checkpoint,
    save_day,
)
from pentad.finance.allweather.engine.models import DayResult, EngineState, initial_state
from pentad.finance.allweather.engine.step import step_day
from pentad.finance.rankings.constants import CORE_ANCHOR


def resolve_days(
    facts: FactsRepository,
    start: str | None,
    end: str | None,
) -> tuple[list[str], str, str]:
    start_date = start or CORE_ANCHOR
    first = facts.first_trading_day(start_date)
    engine_first = facts.first_trading_day(CORE_ANCHOR)
    latest = facts.latest_complete_date()
    if first is None or engine_first is None or latest is None:
        raise AllWeatherDataError("没有可用的交易日/宏观/排名事实")
    end_date = min(end or latest, latest)
    days = facts.trading_days(first, end_date)
    if not days:
        raise AllWeatherDataError(f"区间内没有交易日: {first}..{end_date}")
    return days, engine_first, latest


def prepare_state(
    conn: sqlite3.Connection,
    days: list[str],
    first_engine_day: str,
    calendar: tuple[str, ...],
    reset: bool,
    initial_overlay_exposure: float = 1.0,
) -> EngineState:
    """读取断点/决定冷启动；禁止在没有断点时从中途开始一个组合。"""
    existing_last = latest_date(conn)
    if not reset and existing_last:
        if existing_last > days[-1]:
            raise AllWeatherDataError(
                f"已有数据到 {existing_last}，不能只重算到 {days[-1]}；请先扩大 end 或 reset"
            )
        if existing_last >= days[0]:
            days[:] = [day for day in days if day > existing_last]
            if not days:
                return load_checkpoint(conn, "9999-12-31") or initial_state(
                    overlay_exposure=initial_overlay_exposure
                )

    checkpoint = load_checkpoint(conn, days[0])
    if checkpoint is None and days[0] != first_engine_day:
        raise AllWeatherDataError(
            f"缺少 {days[0]} 之前的引擎断点；请从 {first_engine_day} 全量开始，或先补齐前置区间"
        )
    if checkpoint is not None:
        index = calendar.index(days[0])
        previous_day = calendar[index - 1] if index > 0 else None
        if checkpoint.date != previous_day:
            raise AllWeatherDataError(
                f"断点不连续：{days[0]} 的上一交易日是 {previous_day}，"
                f"但最后一条状态是 {checkpoint.date}；请补齐中间区间或 reset"
            )
    if reset:
        if existing_last and existing_last > days[-1]:
            raise AllWeatherDataError(
                f"reset 区间结束于 {days[-1]}，但已有数据到 {existing_last}；不允许截断历史"
            )
        delete_range(conn, days[0], days[-1])
    return checkpoint or initial_state(overlay_exposure=initial_overlay_exposure)


def run_allweather(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
    reset: bool = False,
) -> dict[str, Any]:
    """按交易日历运行全天候引擎；统一委托 NumPy 全天候批量任务。

    保留旧入口名以兼容调用方；内部使用 `numpy_tasks.run_allweather_numpy`
    一次预加载事实、连续 step_day 并批量落库，输出字段与旧实现一致。
    """
    from pentad.finance.allweather.numpy_tasks import run_allweather_numpy

    return run_allweather_numpy(conn, start=start, end=end, reset=reset)


def run_day_if_stale(conn: sqlite3.Connection, day: str) -> dict[str, Any]:
    """重算并覆盖最后一天；facts 未 settled 时抛 DataNotReady 语义的 AllWeatherDataError。"""
    ensure_schema(conn)
    latest = latest_date(conn)
    if latest and latest > day:
        raise AllWeatherDataError(f"只能修正最后一天：已有 {latest}，请求 {day}")
    facts = FactsRepository(conn)
    if day not in facts.calendar:
        raise AllWeatherDataError(f"{day} 不是交易日")
    settled, reason = facts.settled(day)
    if not settled:
        raise AllWeatherDataError(f"facts_not_settled:{reason}")
    state = load_checkpoint(conn, day)
    first = facts.first_trading_day(CORE_ANCHOR)
    if state is None and day != first:
        raise AllWeatherDataError(f"缺少 {day} 之前的断点")
    if state is not None:
        index = facts.calendar.index(day)
        previous_day = facts.calendar[index - 1] if index > 0 else None
        if state.date != previous_day:
            raise AllWeatherDataError(f"断点不连续：{state.date} != {previous_day}")
    state = state or initial_state(
        overlay_exposure=facts.overlay_exposure_for_day(day)
    )
    result = step_day(state, facts.load_day(day, state))
    save_day(conn, result, ALLWEATHER_RULE_VERSION)
    from pentad.finance.allweather.runtime.peers import run_peer_day_if_stale

    peers = run_peer_day_if_stale(conn, day)
    return {
        "date": day,
        "state": result.state,
        "nav": result.nav,
        "is_rebalance": result.is_rebalance,
        "data_status": result.data_status,
        "peers": peers,
    }


def run_one_day(conn: sqlite3.Connection, date: str) -> DayResult:
    """调试用：只执行并保存某一天，必须已有该日之前的断点。"""
    ensure_schema(conn)
    facts = FactsRepository(conn)
    first = facts.first_trading_day(CORE_ANCHOR)
    if first is None:
        raise AllWeatherDataError("没有交易日")
    checkpoint = load_checkpoint(conn, date)
    if checkpoint is None and date != first:
        raise AllWeatherDataError(f"缺少 {date} 之前的断点")
    if checkpoint is not None:
        index = facts.calendar.index(date)
        previous_day = facts.calendar[index - 1] if index > 0 else None
        if checkpoint.date != previous_day:
            raise AllWeatherDataError(
                f"断点不连续：{date} 的上一交易日是 {previous_day}，最后状态是 {checkpoint.date}"
            )
    state = checkpoint or initial_state(
        overlay_exposure=facts.overlay_exposure_for_day(date)
    )
    result = step_day(state, facts.load_day(date, state))
    save_day(conn, result, ALLWEATHER_RULE_VERSION)
    return result
