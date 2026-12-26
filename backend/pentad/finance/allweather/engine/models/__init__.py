"""全天候日度引擎的数据结构：事实输入、引擎状态、单日结果。"""

from __future__ import annotations

from pentad.finance.allweather.engine.models.facts import (
    AttackDay,
    AttackRank,
    DayFacts,
    DefenseCandidate,
    DefenseDay,
    MacroDay,
    Quote,
)
from pentad.finance.allweather.engine.models.result import (
    DayResult,
    Decision,
    MarkResult,
    PnlRow,
    RebalanceResult,
    Target,
    Trade,
)
from pentad.finance.allweather.engine.models.state import (
    ATTACK,
    BEAR,
    BULL,
    CASH,
    DEFENSE,
    EngineState,
    Holding,
    initial_state,
)

__all__ = [
    "ATTACK",
    "BEAR",
    "BULL",
    "CASH",
    "DEFENSE",
    "AttackDay",
    "AttackRank",
    "DayFacts",
    "DayResult",
    "Decision",
    "DefenseCandidate",
    "DefenseDay",
    "EngineState",
    "Holding",
    "MacroDay",
    "MarkResult",
    "PnlRow",
    "Quote",
    "RebalanceResult",
    "Target",
    "Trade",
    "initial_state",
]
