"""ETF 标的池的共享过滤规则。

宏观广度、进攻评分、防御篮子必须使用同一套“A 股权益”判断，避免各模块各自
维护名称正则。当前以 `etf_category` 分类为准：底层基金类型必须是指数型-股票，
且分类不是 `cross_border` / `bond`；`other` 中区域/国企改革等股票 ETF 与货币、
商品等非股票 ETF 通过 `fund_type` 区分。仅有尚未分类的旧数据才回退到历史名称正则。
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

EQUITY_FUND_TYPE = "指数型-股票"
NON_EQUITY_CATEGORIES = frozenset({"cross_border", "bond"})

# 仅用于未分类数据的兜底，分类字段存在时一律以 etf_category 为准。
DEFENSIVE_EXCLUDE = re.compile(
    r"港|海外|QDII|纳斯达克|标普|恒生|日经|德国|法国|亚太|东南亚|黄金|国债|债"
)
HK_NAME_HINTS = ("港股", "恒生", "恒指", "香港", "H股", "沪港深", "沪深港", "AH")


def is_equity_etf(
    fund_type: str | None,
    category: str | None = None,
    name: str | None = None,
) -> bool:
    """判断 ETF 是否属于统一的 A 股权益池。

    - `fund_type` 必须为 `指数型-股票`（先排除海外股票、固收、货币、商品等类型）；
    - 分类存在时：`category not in ('cross_border', 'bond')`，含股票型 `other`；
    - 分类缺失（尚未分类的旧数据/测试库）才回退到原名称排除正则。
    """
    if fund_type != EQUITY_FUND_TYPE:
        return False
    value = str(category).strip() if category is not None else ""
    if value:
        return value not in NON_EQUITY_CATEGORIES
    return not DEFENSIVE_EXCLUDE.search(name or "")


def is_defensive_equity(
    fund_type: str | None,
    category: str | None = None,
    name: str | None = None,
) -> bool:
    """兼容旧名：宏观广度/防御篮子统一使用 `is_equity_etf`。"""
    return is_equity_etf(fund_type, category, name)


def is_a_share_equity(
    fund_type: str | None,
    category: str | None = None,
    name: str | None = None,
) -> bool:
    """兼容旧名：进攻评分统一使用 `is_equity_etf`。"""
    return is_equity_etf(fund_type, category, name)


def load_etf_meta(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """读取 ETF 基础元数据并附带分类（按 code 排序，供各标的池共用）。

    若测试/旧库尚无 `etf_category` 表，则 category 返回 None，由
    `is_equity_etf` 的名称兜底规则处理，避免最小化 schema 的测试库直接报错。
    """
    has_category = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='etf_category'"
    ).fetchone() is not None
    if has_category:
        sql = (
            "SELECT e.code, e.name, e.fund_type, c.category "
            "FROM etfs e LEFT JOIN etf_category c ON c.code=e.code ORDER BY e.code"
        )
    else:
        sql = "SELECT code, name, fund_type, NULL AS category FROM etfs ORDER BY code"
    return [dict(row) for row in conn.execute(sql)]


__all__ = [
    "DEFENSIVE_EXCLUDE",
    "EQUITY_FUND_TYPE",
    "HK_NAME_HINTS",
    "NON_EQUITY_CATEGORIES",
    "is_a_share_equity",
    "is_defensive_equity",
    "is_equity_etf",
    "load_etf_meta",
]
