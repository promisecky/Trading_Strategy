"""记录页 HTTP 适配：全天候区间走势只读读模型。"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from pentad.composition import get_application

router = APIRouter(prefix="/api/records", tags=["records"])


@router.get("/overview")
def overview(
    start: Optional[str] = None,  # noqa: UP045
    end: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """全天候区间净值、回撤与宏观四象限输入（附带伴生策略净值）。"""
    try:
        return get_application().records.overview(start=start, end=end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/strategies/{strategy}")
def strategy_overview(
    strategy: str,
    start: Optional[str] = None,  # noqa: UP045
    end: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """伴生策略（纯进攻 / 纯防守 / 牛攻熊空）区间日度序列与换仓区间数据。"""
    try:
        return get_application().records.strategy_overview(strategy, start=start, end=end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
