"""用原始两市成交额和融资余额独立检查输入分位，防止排序、对齐或基准口径变化。"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date
from math import isfinite

from base.config import SENTIMENT_MA_WINDOW, SENTIMENT_ZONE_WINDOW


def _rank(history: list[float]) -> float:
    """中秩法，当前值包含在末尾窗口，所有并列观察合计计入一半。"""
    ordered = sorted(history[-SENTIMENT_ZONE_WINDOW:])
    left = bisect_left(ordered, history[-1])
    right = bisect_right(ordered, history[-1])
    return round((left + right) / (2 * len(ordered)) * 100, 1)


def audit_ranks(raw: list[dict], market: list[dict]) -> int:
    """成交额先取五日均值，融资余额直接排名。验证预热后窗口内每一天的两个分位。"""
    dates = [r["date"] for r in raw]
    if not market or dates != sorted(set(dates)) or dates[-len(market) :] != [m["date"] for m in market]:
        raise ValueError("分位原始数据与行情日历错位")
    if len(raw) - len(market) < SENTIMENT_ZONE_WINDOW + SENTIMENT_MA_WINDOW - 2:
        raise ValueError("原始分位预热期不足")
    turnover: list[float] = []
    moving: list[float] = []
    margin: list[float] = []
    for i, r in enumerate(raw):
        day = r["date"]
        if date.fromisoformat(day).isoformat() != day or any(
            not isfinite(r[k]) or r[k] <= 0 for k in ("turnover", "margin")
        ):
            raise ValueError(f"{day} 成交额或融资余额不合法")
        turnover.append(r["turnover"])
        margin.append(r["margin"])
        if len(turnover) >= SENTIMENT_MA_WINDOW:
            moving.append(round(sum(turnover[-SENTIMENT_MA_WINDOW:]) / SENTIMENT_MA_WINDOW, 2))
        j = i - (len(raw) - len(market))
        if j >= 0 and (_rank(moving) != market[j]["tp"] or _rank(margin) != market[j]["mp"]):
            raise ValueError(f"{day} 分位复算不符")
    return 2 * len(market)
