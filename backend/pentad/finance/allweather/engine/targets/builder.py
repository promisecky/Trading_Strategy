"""目标构建分发与可执行性校验。"""

from __future__ import annotations

from collections.abc import Mapping, Set

from pentad.finance.allweather.engine.models import (
    ATTACK,
    CASH,
    DEFENSE,
    DayFacts,
    EngineState,
    Target,
)
from pentad.finance.allweather.engine.targets.attack import (
    apply_split_consensus_factors,
    build_attack_target,
    equal_weights,
    scale_weights,
)
from pentad.finance.allweather.engine.targets.defense import build_defense_target

_DEFENSE_TARGET_STATUSES = {"ok", "defense_empty_treasury", "defense_missing_treasury"}


def build_target(
    target_state: str,
    prev_state: EngineState,
    facts: DayFacts,
    overlay_exposure: float = 1.0,
    excluded_codes: Set[str] | None = None,
    split_consensus_active: bool = False,
    split_consensus_affected_codes: Set[str] | None = None,
    split_consensus_market_factor: float = 1.0,
    split_consensus_industry_factor: float = 1.0,
) -> Target:
    """按目标状态从当日已落库的排名事实构建权重；数据不足返回 blocked_*。

    excluded_codes 仅用于拆分 T+1 命中后的进攻 clean 换仓：从已持仓和候选排名中
    同时剔除命中拆分惩罚的代码，再按既有 TOP5/前15缓冲带补足；普通节点传空。
    split_consensus_* 为 allweather-v8 拆分共识保护：仅对进攻目标生效，整体腿作
    用于全部进攻代码，行业腿作用于命中的代码集合；防御/现金目标不受影响。
    """
    if target_state == ATTACK:
        attack = facts.attack
        if attack is None:
            return Target({}, "blocked_attack_ranking_missing")
        if attack.status == "empty":
            return Target({}, "blocked_attack_ranking_empty")
        if attack.status != "ok":
            return Target({}, f"blocked_attack_ranking_{attack.status}")
        ranks = sorted(attack.ranks, key=lambda row: row.rank)
        if [row.rank for row in ranks] != list(range(1, len(ranks) + 1)):
            return Target({}, "blocked_attack_rank_gap")
        ranked = [row.code for row in ranks]
        if not ranked:
            return Target({}, "blocked_attack_ranking_empty")
        excluded = excluded_codes or frozenset()
        held = [holding.code for holding in prev_state.holdings if holding.code not in excluded]
        ranked = [code for code in ranked if code not in excluded]
        codes = build_attack_target(held, ranked)
        if not codes:
            return Target({}, "blocked_attack_ranking_empty")
        weights = scale_weights(equal_weights(codes), overlay_exposure)
        weights = apply_split_consensus_factors(
            weights,
            active=split_consensus_active,
            market_factor=split_consensus_market_factor,
            industry_factor=split_consensus_industry_factor,
            affected_codes=split_consensus_affected_codes,
        )
        return Target(weights, "ok")

    if target_state == DEFENSE:
        defense = facts.defense
        candidates = defense.candidates if defense is not None else ()
        status = defense.status if defense is not None else "missing"
        target = build_defense_target(candidates, status)
        if target.status not in _DEFENSE_TARGET_STATUSES:
            return Target({}, f"blocked_{target.status}")
        return target

    if target_state == CASH:
        return Target({}, "ok")

    return Target({}, f"blocked_unknown_target_{target_state}")


def target_has_executable_code(
    target_weights: Mapping[str, float],
    prev_state: EngineState,
    facts: DayFacts,
) -> bool:
    """目标里至少有一个能在 D 收盘建立/继续的代码，避免无价格时清空旧持仓。"""
    held = {holding.code for holding in prev_state.holdings}
    for code, weight in target_weights.items():
        if weight <= 0:
            continue
        quote = facts.quotes.get(code)
        if code in held or (quote is not None and quote.close is not None and not quote.stale):
            return True
    return False
