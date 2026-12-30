"""今日数据 HTTP 适配：只保留总览与策略依据上下文两个只读接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from pentad.composition import get_application

router = APIRouter(prefix="/api/today", tags=["today"])


@router.get("")
def today_overview_section() -> dict[str, Any]:
    """今日页实时总览：status、calendar、macro、strategy、official、rebalance。"""
    return get_application().today.overview()


@router.get("/context")
def today_context_section() -> dict[str, Any]:
    """策略依据上下文：rankings 排名快照与 segment 最近区间统计。"""
    return get_application().today.context()
