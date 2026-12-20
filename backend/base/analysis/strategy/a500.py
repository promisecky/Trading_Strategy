"""中证 A500 与沪深 300 走势接近，复用 510300 正式版择时，以 159352 价格计量。

2025-04-07 旧调用遗漏成交额与融资分位，使两端方向相反。由路由一次性注入完整
参考行情，再通过共享函数映射，避免上市或停牌前缺失买点导致孤立卖出。
"""

from __future__ import annotations

from base.analysis.strategy.hs300 import run_hs300_strategy
from base.analysis.strategy.reference import map_reference

A500_CODE = "159352"


def run_a500_strategy(a500_rows: list[dict], hs300_rows: list[dict] | None) -> dict:
    """hs300_rows 使用路由注入分位后的日线，与沪深 300 页面同口径。"""
    signals = run_hs300_strategy(hs300_rows or [])["trades"]
    return map_reference(A500_CODE, a500_rows, signals, "复用沪深300信号")
