"""防御目标：读取已落库的 selected top3 + vol，复现 40/60 目标权重。"""

from __future__ import annotations

from collections.abc import Sequence

from pentad.core.contracts import TREASURY_CODE
from pentad.finance.allweather.engine.models import DefenseCandidate, Target
from pentad.finance.rankings.targets import target_from_ranking


def build_defense_target(
    candidates: Sequence[DefenseCandidate],
    status: str = "ok",
) -> Target:
    """无 selected 或明细缺失时用 100% 国债，与现有防御空篮子口径一致。"""
    selected = [row for row in candidates if row.selected]
    if status in {"missing", "failed"}:
        return Target({TREASURY_CODE: 1.0}, "defense_missing_treasury")
    if not selected:
        return Target({TREASURY_CODE: 1.0}, "defense_empty_treasury")
    ranking = [
        {"code": row.code, "vol": row.vol, "selected": True}
        for row in selected
    ]
    return Target(target_from_ranking(ranking), "ok")
