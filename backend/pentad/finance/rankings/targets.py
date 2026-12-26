"""排名到目标权重的纯函数：不读数据库、不依赖 pandas。

防御排名明细和全天候防御目标共用这一份口径。
"""

from __future__ import annotations

from typing import Any

from pentad.core.contracts import EQUITY_WEIGHT, TREASURY_CODE


def weights_from_selection(codes: list[str], vols: dict[str, float]) -> dict[str, float]:
    """逆波动率权重：动态权益合计 EQUITY_WEIGHT，单票不超过权益的 50%。"""
    if not codes:
        return {}
    raw = {c: 1.0 / max(vols.get(c, 0.30), 1e-6) for c in codes}
    total = sum(raw.values())
    weights = {c: EQUITY_WEIGHT * raw[c] / total for c in codes}
    cap = EQUITY_WEIGHT * 0.50
    for _ in range(4):
        excess = sum(max(0.0, x - cap) for x in weights.values())
        if excess <= 1e-12:
            break
        free = [c for c in codes if weights[c] < cap - 1e-12]
        for c in codes:
            weights[c] = min(weights[c], cap)
        if not free:
            break
        for c in free:
            weights[c] += excess / len(free)
    out = {c: round(x, 6) for c, x in weights.items()}
    residual = round(EQUITY_WEIGHT - sum(out.values()), 6)
    if residual:
        code = max(out, key=out.get)
        if out[code] + residual <= cap + 1e-12:
            out[code] = round(out[code] + residual, 6)
    return out


def target_from_ranking(ranking: list[dict[str, Any]]) -> dict[str, float]:
    """从已落库的防御排名明细复现目标权重，不重算因子。"""
    selected = [row for row in ranking if row.get("selected")]
    if not selected:
        return {TREASURY_CODE: 1.0}
    codes = [str(row["code"]) for row in selected]
    vols = {
        str(row["code"]): float(row["vol"])
        for row in selected
        if isinstance(row.get("vol"), (int, float))
    }
    weights = weights_from_selection(codes, vols)
    treasury = round(1.0 - sum(weights.values()), 6)
    if treasury > 0:
        weights[TREASURY_CODE] = treasury
    return weights


__all__ = ["target_from_ranking", "weights_from_selection"]
