"""伴生策略：纯进攻 / 纯防守 / 牛攻熊空；复用同一套纯引擎 step_day。

- pure_attack：强制宏观为牛，初始现金在允许建仓/轮动节点建仓后始终持有进攻组合；
- pure_defense：强制宏观为熊，初始现金建仓后始终持有防御组合；
- attack_cash：注入裸危险象限判定政策（`raw_danger_regime`，无恐慌出清豁免）+
  `bear_target=CASH`，牛市按全天候进攻规则参与、危险象限当日收盘清仓为现金、
  熊市空仓等待、解除后在偶数允许建仓日重新进攻；全程不进入防御；
- 三者保留原有 overlay / 主题乘数 / split_clean / v8 共识保护（进攻）与防御目标；
  展示用宏观字段替换回当日实际宏观，便于记录页展示；
- 三层结构：宏观事实与日历节点全策略共用，牛熊解释（滞回与否）只作为
  `step_day(regime_policy=...)` 的策略层参数注入，互不污染。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.data.facts import AllWeatherDataError, FactsRepository
from pentad.finance.allweather.data.store import (
    ATTACK_CASH,
    PEER_STRATEGIES,
    PURE_ATTACK,
    PURE_DEFENSE,
    ensure_schema,
    load_strategy_checkpoint,
    save_strategy_results,
)
from pentad.finance.allweather.engine.models import (
    CASH,
    DayFacts,
    DayResult,
    EngineState,
    MacroDay,
    initial_state,
)
from pentad.finance.allweather.engine.regime import hysteresis_regime, raw_danger_regime
from pentad.finance.allweather.engine.step import step_day
from pentad.finance.rankings.constants import CORE_ANCHOR

PEER_LABELS: dict[str, str] = {
    PURE_ATTACK: "纯进攻策略",
    PURE_DEFENSE: "纯防守策略",
    ATTACK_CASH: "牛攻熊空策略",
}


def _forced_macro(actual: MacroDay | None, day: str, strategy: str) -> MacroDay:
    """纯进攻/纯防守的强制宏观；牛攻熊空不使用该函数。"""
    if strategy == PURE_ATTACK:
        if actual is None:
            return MacroDay(date=day, risk_condition=False)
        return replace(actual, risk_condition=False, up_ratio_ma10=None)
    if actual is None:
        return MacroDay(date=day, risk_condition=True)
    return replace(actual, risk_condition=True, up_ratio_ma10=None)


def step_peer_day(
    prev_state: EngineState,
    facts: DayFacts,
    strategy: str,
) -> tuple[DayResult, EngineState]:
    """执行伴生策略一日，返回 ``(display_result, next_state)``。

    三层结构下各策略只替换自己的判定政策/宏观输入，不改公共事实：

    - ``attack_cash``：注入裸危险象限政策（``raw_danger_regime``，无恐慌出清豁免）
      + ``bear_target=CASH``，进攻遇熊当日清仓；宏观与 regime 天然即自身口径；
    - ``pure_attack`` / ``pure_defense``：用强制宏观决策，展示回当日实际宏观与
      实际 regime（沿用全天候滞回口径），避免把强制方向误显示为真实宏观。
    """
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown peer strategy: {strategy}")
    actual_macro = facts.macro
    if strategy == ATTACK_CASH:
        raw = step_day(prev_state, facts, bear_target=CASH, regime_policy=raw_danger_regime)
        return raw, raw.state_after
    forced_facts = replace(
        facts,
        macro=_forced_macro(actual_macro, facts.date, strategy),
    )
    raw = step_day(prev_state, forced_facts)
    actual_regime = hysteresis_regime(actual_macro, prev_state.state)
    return replace(raw, macro=actual_macro, regime=actual_regime), raw.state_after


def validate_peer_day(conn: Any, day: str, repository: FactsRepository | None = None) -> FactsRepository:
    """校验 day 是交易日且事实已 settled；返回仓库实例供调用方复用。"""
    repo = repository or FactsRepository(conn)
    if day not in repo.calendar:
        raise AllWeatherDataError(f"{day} 不是交易日")
    settled, reason = repo.settled(day)
    if not settled:
        raise AllWeatherDataError(f"facts_not_settled:{reason}")
    return repo


def run_peer_day_if_stale(conn: Any, day: str) -> dict[str, Any]:
    """盘后/单日 patch：把三个伴生策略各自追加或更新到 ``day``。

    前置条件：``day`` 的宏观、排名、行情已 settled，且每个纯策略存在前一交易日
    断点（首日可从初始现金开始）；只写 ``strategy_*`` 表，不触碰全天候表；
    缺少断点时抛 ``AllWeatherDataError``，提示先全量重建。
    """
    ensure_schema(conn)
    repo = validate_peer_day(conn, day)
    first_day = repo.first_trading_day(CORE_ANCHOR)
    index = repo.calendar.index(day)
    previous_day = repo.calendar[index - 1] if index > 0 else None
    summary: dict[str, Any] = {}
    for strategy in PEER_STRATEGIES:
        state = load_strategy_checkpoint(conn, strategy, day)
        if state is None:
            if day != first_day:
                raise AllWeatherDataError(
                    f"缺少 {strategy} 的 {day} 前断点，请先全量重建伴生策略"
                )
            state = initial_state(overlay_exposure=repo.overlay_exposure_for_day(day))
        elif previous_day is not None and state.date != previous_day:
            raise AllWeatherDataError(
                f"{strategy} 断点不连续：{day} 的上一交易日是 {previous_day}，"
                f"最后一条状态是 {state.date}"
            )
        facts = repo.load_day(day, state)
        result, _next_state = step_peer_day(state, facts, strategy)
        save_strategy_results(conn, strategy, [result], ALLWEATHER_RULE_VERSION)
        summary[strategy] = {
            "date": result.date,
            "state": result.state,
            "nav": result.nav,
            "is_rebalance": result.is_rebalance,
        }
    return summary


def prepare_peer_state(
    conn: Any,
    strategy: str,
    first_day: str,
    first_engine_day: str,
    calendar: tuple[str, ...],
    initial_overlay_exposure: float,
) -> EngineState:
    """为区间重放读取伴生策略起跑断点；缺历史且非首日时拒绝中途起跑。"""
    state = load_strategy_checkpoint(conn, strategy, first_day)
    if state is None:
        if first_day != first_engine_day:
            raise AllWeatherDataError(
                f"缺少 {strategy} 的 {first_day} 前断点，请先全量重建伴生策略"
            )
        return initial_state(overlay_exposure=initial_overlay_exposure)
    index = calendar.index(first_day)
    previous_day = calendar[index - 1] if index > 0 else None
    if state.date != previous_day:
        raise AllWeatherDataError(
            f"{strategy} 断点不连续：{first_day} 的上一交易日是 {previous_day}，"
            f"最后一条状态是 {state.date}"
        )
    return state


__all__ = [
    "PEER_LABELS",
    "prepare_peer_state",
    "run_peer_day_if_stale",
    "step_peer_day",
    "validate_peer_day",
]
