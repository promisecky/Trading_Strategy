"""信号用连续价格，记账用原始价格。仅允许显式分红和份额折算。

510150 的后复权三位小数舍入曾在 2025 年被识别成多次虚假分红；
515880 折算登记日与价格切换日不同。这里输入按实际行情生效日对齐，
仅利用当日已生效的事件与前收盘，不用整段历史回归估因子。
"""

from __future__ import annotations

from datetime import date
from math import isfinite

PRICE_DIGITS = 10  # 保留远高于市场报价的精度，避免浮点尾差形成假突破
OHLC = ("open", "high", "low", "close")


def _check(bar: dict, prev: float) -> None:
    day = bar["date"]
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError(f"{day} 日期格式")
    if any(not isfinite(bar[k]) or bar[k] <= 0 for k in (*OHLC, "volume")):
        raise ValueError(f"{day} 价格或成交量不合法")
    if not (bar["low"] <= min(bar["open"], bar["close"]) <= max(bar["open"], bar["close"]) <= bar["high"]):
        raise ValueError(f"{day} 高低价矛盾")
    dps, split = bar.get("dps", 0.0), bar.get("split", 1.0)
    if not isfinite(split) or split <= 0 or not isfinite(dps) or dps < 0:
        raise ValueError(f"{day} 公司行动数值异常")
    if dps and (
        dps >= prev
        or split != 1
        or not bar.get("pay_date")
        or date.fromisoformat(bar["pay_date"]) < date.fromisoformat(day)
    ):
        raise ValueError(f"{day} 分红信息不完整或冲突")
    if split != 1 and not prev:
        raise ValueError(f"{day} 首日折算无前收")


def continuous(bars: list[dict]) -> list[dict]:
    """按照除息参考价衔接分析序列，成交量保持原单位。输入不可重复或乱序。"""
    last = ""
    previous, factor = 0.0, 1.0
    result = []
    for bar in bars:
        day = bar["date"]
        if day <= last:
            raise ValueError(f"{day} 日期乱序或重复")
        _check(bar, previous)
        factor *= bar.get("split", 1.0)
        if bar.get("dps"):
            factor *= previous / (previous - bar["dps"])
        item = {k: round(bar[k] * factor, PRICE_DIGITS) for k in OHLC}
        result.append({**item, "date": day, "volume": bar["volume"]})
        previous, last = bar["close"], day
    return result


def audit_window(bars: list[dict], calendar: list[str]) -> None:
    """只对有完整交易日历和第二来源开收盘的研究窗口给出比较。"""
    if not calendar or calendar != sorted(set(calendar)):
        raise ValueError("日历为空、乱序或重复")
    window = [b for b in bars if calendar[0] <= b["date"] <= calendar[-1]]
    if [b["date"] for b in window] != calendar:
        raise ValueError("日历与行情日期不匹配，请核实停牌和缺失")
    previous = next((bar["close"] for bar in reversed(bars) if bar["date"] < calendar[0]), 0.0)
    for b in window:
        _check(b, previous)
        previous = b["close"]
        if b["open"] != b.get("check_open") or b["close"] != b.get("check_close"):
            raise ValueError(f"{b['date']} 开收盘缺少第二来源或存在差异")
