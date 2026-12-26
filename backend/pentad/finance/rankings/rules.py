"""排名/换仓纯规则：所有消费方（排名、全天候、后续 trades）共用。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pentad.finance.rankings.constants import (
    ATTACK_RULE_VERSION,
    CORE_ANCHOR,
    DEFENSE_RULE_VERSION,
    HOLD_BUFFER_RANK,
    HOLD_TOP,
    REBALANCE_EVERY,
    TREASURY_CODE,
)
from pentad.finance.rankings.scoring.core.rebalance import rebalance
from pentad.finance.rankings.targets import target_from_ranking


class RankingRules:
    core_anchor = CORE_ANCHOR
    rebalance_every = REBALANCE_EVERY
    hold_top = HOLD_TOP
    hold_buffer_rank = HOLD_BUFFER_RANK
    treasury_code = TREASURY_CODE
    attack_rule_version = ATTACK_RULE_VERSION
    defense_rule_version = DEFENSE_RULE_VERSION

    def attack_target(self, held: Sequence[str], ranked: Sequence[str]) -> list[str]:
        return rebalance(list(held), list(ranked), top=HOLD_TOP, buffer=HOLD_BUFFER_RANK)

    def defense_target(self, ranking: list[dict[str, Any]]) -> dict[str, float]:
        return target_from_ranking(ranking)
