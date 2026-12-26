"""全天候日度引擎入口：主流程 `step_day` 只编排，每个阶段放在独立子方法中。

`step_day(prev_state, facts)` 是纯引擎唯一入口；阅读主方法即可看到一天的完整流程，
每个子方法都按执行顺序排列在下方，可单独查看该阶段的输入、规则与输出。

所有规则均为纯函数；不读数据库、不看未来数据。
"""

from __future__ import annotations

from dataclasses import dataclass

from pentad.finance.allweather.engine.accounting import data_note, segment_return
from pentad.finance.allweather.engine.calendar import (
    is_entry_node,
    is_rebalance_node,
    trading_days_between,
)
from pentad.finance.allweather.engine.decision import decide_day
from pentad.finance.allweather.engine.execution.rebalance import (
    execute_close_rebalance,
    normalise_positions,
)
from pentad.finance.allweather.engine.execution.valuation import mark_holdings_to_close
from pentad.finance.allweather.engine.models import (
    ATTACK,
    DEFENSE,
    DayFacts,
    DayResult,
    Decision,
    EngineState,
    Holding,
    MarkResult,
    Target,
    Trade,
)
from pentad.finance.allweather.engine.regime import RegimePolicy, hysteresis_regime
from pentad.finance.allweather.engine.sizing import (
    clamp_theme_multiplier,
    combine_attack_exposure,
    step_exposure,
)
from pentad.finance.allweather.engine.targets.builder import (
    build_target,
    target_has_executable_code,
)

__all__ = ["decide_day", "step_day"]


def step_day(
    prev_state: EngineState,
    facts: DayFacts,
    *,
    bear_target: str = DEFENSE,
    regime_policy: RegimePolicy = hysteresis_regime,
) -> DayResult:
    """执行一个交易日（主方法）：按固定顺序调用各子方法，返回日度结果。

    三层结构的第 3 层入口：宏观事实（第 1 层）如何解释成 bull/bear 由注入的
    ``regime_policy`` 决定（滞回是策略偏好，不是市场属性）；日历节点（第 2 层）
    在 ``_decide_today`` 内判定。默认政策为全天候的 35/30 恐慌出清滞回；
    伴生策略可注入自己的口径（如牛攻熊空的裸危险象限），互不污染。
    """
    # 1) 盯市：上一交易日持仓 × D 收盘价 → 当日收益、贡献、漂移权重与 NAV。
    valuation = _mark_day(prev_state, facts)

    # 2) 仓位缩放信号：每日更新波动率暴露路径、主题结构乘数与有效进攻暴露。
    signals = _update_signals(prev_state, facts)

    # 3) 判宏观：按本策略的判定政策把宏观事实解释成 bull / bear / null。
    regime = _classify_market(prev_state, facts, regime_policy)

    # 4) 决策：今天是否调仓？调到什么状态？（6 日轮动 + 偶数允许建仓/转攻）
    timing = _decide_today(prev_state, facts, regime, bear_target)

    # 5) 构建目标：只在决策要求调仓时构建，数据不足/缺价则回滚为 blocked。
    plan = _plan_target(prev_state, facts, timing.decision, signals)

    # 6) 执行：可调仓则收盘换仓；否则只按价格漂移延续原持仓。
    if plan.is_rebalance:
        outcome = _execute_rebalance(prev_state, facts, valuation, timing.decision, plan)
    else:
        outcome = _drift_holdings(prev_state, facts, valuation, plan)

    # 7) 收尾：生成下一交易日 checkpoint 与 DayResult。
    state_after = _build_state_after(facts, valuation, signals, outcome)
    return _build_day_result(
        prev_state,
        facts,
        valuation,
        signals,
        timing,
        plan,
        outcome,
        state_after,
    )


# ---------------------------------------------------------------------------
# 子方法内部使用的中间结构（只在本文件流转，不进入持久层）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Valuation:
    """盯市阶段结果：当日估值与漂移后的持仓。"""

    marked: MarkResult
    nav_start: float
    nav: float
    day_return: float
    contribution_sum: float
    stale_prices: bool


@dataclass(frozen=True)
class _Signals:
    """仓位缩放阶段结果：下一日暴露路径与固定节点用的进攻暴露。"""

    overlay_exposure_start: float
    overlay_exposure: float
    theme_risk_multiplier: float
    effective_attack_exposure: float


@dataclass(frozen=True)
class _DecisionContext:
    """宏观与节点决策阶段结果。"""

    regime: str | None
    days_since: int | None
    is_due: bool
    decision: Decision


@dataclass(frozen=True)
class _TargetPlan:
    """目标阶段结果；is_rebalance=False 表示保持原持仓。"""

    target: Target | None
    is_rebalance: bool
    reason: str


@dataclass(frozen=True)
class _Outcome:
    """执行或漂移后的持仓、记账与状态字段。"""

    is_rebalance: bool
    state: str
    positions: tuple[Holding, ...]
    cash_weight: float
    trades: tuple[Trade, ...]
    turnover: float
    skipped: tuple[str, ...]
    data_status: str
    data_note: str
    last_rebalance_date: str | None
    closed_segment_return: float | None
    segment_start_date: str | None
    segment_start_nav: float
    segment_return: float


# ---------------------------------------------------------------------------
# 子方法：按 step_day 的执行顺序排列
# ---------------------------------------------------------------------------


def _mark_day(prev_state: EngineState, facts: DayFacts) -> _Valuation:
    """步骤 1：用 D 收盘盯市上一交易日持仓，并计算 NAV、当日收益与贡献。"""
    marked = mark_holdings_to_close(
        prev_state.holdings,
        prev_state.cash_weight,
        facts.quotes,
        facts.date,
        sleeve=prev_state.state,
    )
    nav_start = prev_state.nav
    nav = round(nav_start * (1.0 + marked.day_return), 8)
    day_return = round(nav / nav_start - 1.0, 8) if nav_start else 0.0
    contribution_sum = round(sum(row.contribution for row in marked.pnl), 8)
    stale_prices = any(row.stale for row in marked.pnl)
    return _Valuation(
        marked=marked,
        nav_start=nav_start,
        nav=nav,
        day_return=day_return,
        contribution_sum=contribution_sum,
        stale_prices=stale_prices,
    )


def _update_signals(prev_state: EngineState, facts: DayFacts) -> _Signals:
    """步骤 2：更新每日仓位缩放信号（只更新路径，不因此产生交易）。"""
    overlay_exposure_start = prev_state.overlay_exposure
    overlay_exposure = step_exposure(overlay_exposure_start, facts.overlay_vol20)
    theme_risk_multiplier = clamp_theme_multiplier(facts.theme_risk_multiplier)
    effective_attack_exposure = combine_attack_exposure(
        overlay_exposure, theme_risk_multiplier
    )
    return _Signals(
        overlay_exposure_start=overlay_exposure_start,
        overlay_exposure=overlay_exposure,
        theme_risk_multiplier=theme_risk_multiplier,
        effective_attack_exposure=effective_attack_exposure,
    )


def _classify_market(
    prev_state: EngineState,
    facts: DayFacts,
    regime_policy: RegimePolicy,
) -> str | None:
    """步骤 3：按注入的判定政策解释宏观事实；宏观缺失返回 None（阻断）。"""
    return regime_policy(facts.macro, prev_state.state)


def _decide_today(
    prev_state: EngineState,
    facts: DayFacts,
    regime: str | None,
    bear_target: str = DEFENSE,
) -> _DecisionContext:
    """步骤 4：计算轮动/建仓节点标记与距上次调仓天数，再查状态机决策表。"""
    days_since = trading_days_between(
        facts.calendar, prev_state.last_rebalance_date, facts.date
    )
    is_due = is_rebalance_node(facts.calendar, facts.date)
    allow_entry = is_entry_node(facts.calendar, facts.date)
    decision = decide_day(
        prev_state, regime, is_due, allow_entry, bear_target=bear_target
    )
    # 进攻③插（流水线唯一编外分支）：拆分 T+1 命中当前进攻持仓且当天非轮动节点时，
    # 把 decide_day 给出的 attack_hold（睡觉）覆盖为当日强制 clean 换仓；轮动日无需覆盖，
    # 正常轮换已按排名惩罚剔除被票。网格不因本次插队移动。
    if (
        decision.reason == "attack_hold"
        and facts.split_trigger
        and any(holding.code in facts.split_penalized_codes for holding in prev_state.holdings)
    ):
        decision = Decision(ATTACK, True, "split_clean")
    return _DecisionContext(
        regime=regime,
        days_since=days_since,
        is_due=is_due,
        decision=decision,
    )


def _plan_target(
    prev_state: EngineState,
    facts: DayFacts,
    decision: Decision,
    signals: _Signals,
) -> _TargetPlan:
    """步骤 5：只为调仓日构建目标；阻断原因在此统一确定，不执行任何交易。"""
    if not decision.is_rebalance:
        return _TargetPlan(target=None, is_rebalance=False, reason=decision.reason)

    target = build_target(
        decision.target_state,
        prev_state,
        facts,
        overlay_exposure=signals.effective_attack_exposure,
        excluded_codes=(
            facts.split_penalized_codes if decision.reason == "split_clean" else None
        ),
        split_consensus_active=facts.split_consensus_active,
        split_consensus_affected_codes=facts.split_consensus_affected_codes,
        split_consensus_market_factor=facts.split_consensus_market_factor,
        split_consensus_industry_factor=facts.split_consensus_industry_factor,
    )
    if target.status.startswith("blocked_"):
        return _TargetPlan(target=target, is_rebalance=False, reason=target.status)
    if target.weights and not target_has_executable_code(
        target.weights, prev_state, facts
    ):
        return _TargetPlan(
            target=target,
            is_rebalance=False,
            reason="blocked_price_missing",
        )
    return _TargetPlan(target=target, is_rebalance=True, reason=decision.reason)


def _execute_rebalance(
    prev_state: EngineState,
    facts: DayFacts,
    valuation: _Valuation,
    decision: Decision,
    plan: _TargetPlan,
) -> _Outcome:
    """步骤 6a：在 D 收盘把漂移持仓换到目标，并关闭旧 segment、开启新 segment。"""
    target = plan.target
    assert target is not None
    rebalanced = execute_close_rebalance(
        date=facts.date,
        reason=decision.reason,
        drifted=valuation.marked.drifted,
        target_weights=target.weights,
        quotes=facts.quotes,
        names=facts.names,
    )
    positions, cash_weight = normalise_positions(
        rebalanced.positions, rebalanced.cash_weight
    )
    data_status = (
        "degraded"
        if rebalanced.status != "ok" or target.status != "ok"
        else "ok"
    )
    notes = [data_note(facts, valuation.stale_prices), rebalanced.note, target.note]
    if target.status != "ok":
        notes.append(target.status)
    closed_segment_return = (
        segment_return(valuation.nav, prev_state.segment_start_nav)
        if prev_state.segment_start_date
        else None
    )
    return _Outcome(
        is_rebalance=True,
        state=decision.target_state,
        positions=positions,
        cash_weight=cash_weight,
        trades=rebalanced.trades,
        turnover=round(rebalanced.turnover, 8),
        skipped=rebalanced.skipped,
        data_status=data_status,
        data_note=",".join(part for part in notes if part),
        last_rebalance_date=facts.date,
        closed_segment_return=closed_segment_return,
        segment_start_date=facts.date,
        segment_start_nav=valuation.nav,
        segment_return=0.0,
    )


def _drift_holdings(
    prev_state: EngineState,
    facts: DayFacts,
    valuation: _Valuation,
    plan: _TargetPlan,
) -> _Outcome:
    """步骤 6b：不调仓（含 blocked / 非节点 / 持有）时只按价格漂移延续持仓。"""
    positions, cash_weight = normalise_positions(
        valuation.marked.drifted, valuation.marked.cash_weight
    )
    if plan.reason.startswith("blocked_"):
        data_status = "blocked"
    else:
        data_status = "degraded" if valuation.stale_prices else "ok"
    segment_start_date = prev_state.segment_start_date or facts.date
    segment_start_nav = prev_state.segment_start_nav
    return _Outcome(
        is_rebalance=False,
        state=prev_state.state,
        positions=positions,
        cash_weight=cash_weight,
        trades=(),
        turnover=0.0,
        skipped=(),
        data_status=data_status,
        data_note=data_note(facts, valuation.stale_prices),
        last_rebalance_date=prev_state.last_rebalance_date,
        closed_segment_return=None,
        segment_start_date=segment_start_date,
        segment_start_nav=segment_start_nav,
        segment_return=segment_return(valuation.nav, segment_start_nav),
    )


def _build_state_after(
    facts: DayFacts,
    valuation: _Valuation,
    signals: _Signals,
    outcome: _Outcome,
) -> EngineState:
    """步骤 7a：组装下一交易日使用的 checkpoint。"""
    return EngineState(
        date=facts.date,
        state=outcome.state,
        holdings=outcome.positions,
        cash_weight=outcome.cash_weight,
        nav=valuation.nav,
        last_rebalance_date=outcome.last_rebalance_date,
        segment_start_date=outcome.segment_start_date,
        segment_start_nav=outcome.segment_start_nav,
        overlay_exposure=signals.overlay_exposure,
    )


def _build_day_result(
    prev_state: EngineState,
    facts: DayFacts,
    valuation: _Valuation,
    signals: _Signals,
    timing: _DecisionContext,
    plan: _TargetPlan,
    outcome: _Outcome,
    state_after: EngineState,
) -> DayResult:
    """步骤 7b：组装最终 DayResult（落库或盘中返回的唯一输出）。"""
    return DayResult(
        date=facts.date,
        state_before=prev_state.state,
        state=outcome.state,
        regime=timing.regime,
        is_rebalance=outcome.is_rebalance,
        reason=plan.reason,
        last_rebalance_date=outcome.last_rebalance_date,
        days_since_rebalance=timing.days_since,
        is_due=timing.is_due,
        nav_start=valuation.nav_start,
        nav=valuation.nav,
        day_return=valuation.day_return,
        contribution_sum=valuation.contribution_sum,
        cash_weight_start=prev_state.cash_weight,
        segment_start_date=outcome.segment_start_date,
        segment_start_nav=outcome.segment_start_nav,
        segment_return=outcome.segment_return,
        closed_segment_return=outcome.closed_segment_return,
        cash_weight=outcome.cash_weight,
        turnover=outcome.turnover,
        positions=outcome.positions,
        pnl=valuation.marked.pnl,
        trades=outcome.trades,
        macro=facts.macro,
        data_status=outcome.data_status,
        data_note=outcome.data_note,
        qfq_revision=facts.qfq_revision,
        state_after=state_after,
        skipped=outcome.skipped,
        overlay_exposure_start=signals.overlay_exposure_start,
        overlay_exposure=signals.overlay_exposure,
        overlay_vol20=facts.overlay_vol20,
        theme_risk_multiplier=signals.theme_risk_multiplier,
        split_consensus_active=facts.split_consensus_active,
        split_consensus_industries=facts.split_consensus_industries,
        split_consensus_market_factor=facts.split_consensus_market_factor,
        split_consensus_industry_factor=facts.split_consensus_industry_factor,
    )
