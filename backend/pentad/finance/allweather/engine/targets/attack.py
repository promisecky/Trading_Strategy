"""进攻目标：TOP5 + TOP15 缓冲，等权。

行情/排名已由事实层筛选；这里只做“保留谁、卖谁、补谁”的纯规则。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pentad.finance.rankings.constants import HOLD_BUFFER_RANK, HOLD_TOP
from pentad.finance.rankings.scoring.core.rebalance import rebalance


def build_attack_target(
    held_codes: Sequence[str],
    ranked_codes: Sequence[str],
) -> list[str]:
    """复用一个 canonical rebalance 函数：rank 1..15 保留，池外/掉出卖出，空位按 rank 补足。"""
    return rebalance(list(held_codes), list(ranked_codes), top=HOLD_TOP, buffer=HOLD_BUFFER_RANK)


def equal_weights(codes: Sequence[str]) -> dict[str, float]:
    """进攻目标等权；与现有节点目标 round(1/n, 8) 同口径。"""
    if not codes:
        return {}
    weight = round(1 / len(codes), 8)
    return {str(code): weight for code in codes}


def scale_weights(weights: dict[str, float], exposure: float) -> dict[str, float]:
    """按 overlay 暴露缩放目标权重；其余部分由账本自动留作现金。"""
    value = min(1.0, max(0.0, float(exposure)))
    if value >= 1.0:
        return dict(weights)
    return {code: round(weight * value, 8) for code, weight in weights.items()}


def apply_split_consensus_factors(
    weights: Mapping[str, float],
    *,
    active: bool,
    market_factor: float,
    industry_factor: float,
    affected_codes: frozenset[str] | set[str] | None = None,
) -> dict[str, float]:
    """对进攻目标施加拆分共识双重保护：先整体腿，再对命中行业叠加行业腿。

    仅在固定节点或 ``split_clean`` 构建目标时调用；不改变排名、不产生额外换仓日。
    两层因子均按 0~1 clamp，结果保留 8 位小数；未命中部分自然留作现金。
    """
    if not active:
        return dict(weights)
    market = min(1.0, max(0.0, float(market_factor)))
    industry = min(1.0, max(0.0, float(industry_factor)))
    affected = affected_codes or frozenset()
    adjusted: dict[str, float] = {}
    for code, weight in weights.items():
        factor = market * (industry if code in affected else 1.0)
        adjusted[str(code)] = round(float(weight) * factor, 8)
    return adjusted
