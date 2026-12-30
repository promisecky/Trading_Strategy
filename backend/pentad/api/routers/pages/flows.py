"""份额流量页 HTTP 适配：全市场 ETF 一级市场净申赎只读读模型。

数据源为物化表 etf_flow_daily（唯一生产者 RefreshEtfFlows）；本路由严格只读，
表为空时返回空序列，由页面提示手动刷新，不在请求路径里兜底重算。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from pentad.composition import get_application
from pentad.core.db import get_conn

router = APIRouter(prefix="/api/flows", tags=["flows"])


@router.get("/meta")
def meta() -> dict[str, Any]:
    """物化表覆盖范围：first/latest/rows，页面据此提示数据新鲜度。"""
    return get_application().readers.flows.meta(get_conn())


@router.get("/daily")
def daily(start: str, end: str) -> dict[str, Any]:
    """区间内按日×类别的净申赎汇总（主图数据）。"""
    return {"rows": get_application().readers.flows.daily_series(get_conn(), start, end)}


@router.get("/day/{day}")
def day_detail(day: str, limit: int = 8) -> dict[str, Any]:
    """单日净申购/净赎回 TOP 明细（悬停展开）。"""
    return get_application().readers.flows.day_detail(get_conn(), day, limit=limit)


@router.get("/range")
def range_stats(start: str, end: str, top_n: int = 20) -> dict[str, Any]:
    """区间累计：分类合计、单基金 TOP 增/减、宽基金额最大的交易日。"""
    return get_application().readers.flows.range_stats(get_conn(), start, end, top_n=top_n)


@router.get("/cost/{code}")
def cost(code: str, start: str, end: str) -> dict[str, Any]:
    """单只宽基的移动加权估算成本线 + 建仓筹码成本分布（选择标的后展示）。"""
    return get_application().readers.flows.cost_and_chips(get_conn(), code, start, end)


@router.get("/buckets")
def buckets(start: str, end: str) -> dict[str, Any]:
    """可选指数堆列表（按区间净申赎金额排序），供前端指数选择器。"""
    return {"rows": get_application().readers.flows.index_buckets(get_conn(), start, end)}


@router.get("/cost-index/{label}")
def cost_index(label: str, start: str, end: str) -> dict[str, Any]:
    """按指数合并的成本线 + 筹码分布（成本以指数点位表达，与指数走势可比）。"""
    return get_application().readers.flows.cost_and_chips_by_index(get_conn(), label, start, end)


@router.get("/overview")
def overview(start: str, end: str) -> dict[str, Any]:
    """全宽基资金水位 + 各指数堆当前浮盈 + 金额加权综合浮盈。"""
    return get_application().readers.flows.flow_overview(get_conn(), start, end)
