"""按 ETF 风险来源定义先验及反例，对同一标的使用相同的预热和波动率预算。

2024 年 9 月券商的快速反转支持短突破，2025 年通信上涨支持更慢的离场。
2024 年 8 月科创和双创同时下挫，不能把同指数的多个产品当成独立仓位。
所有参数跨品种共享，逐只选择只能使用此前已知的年度数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from statistics import fmean, median, stdev

FAST = "break20"
SLOW = "break60"
DIP = "dip"
REBOUND = "rebound"
NATIVE = "native"
HOLD = "hold"
METHODS = (FAST, SLOW, DIP, REBOUND)
# 标的特征、风险组、价格规则先验。风险组内同时最多持有一只。
PROFILE = {
    "510300": ("沪深300", "large", REBOUND),
    "510050": ("上证50", "large", REBOUND),
    "159352": ("中证A500", "large", REBOUND),
    "510500": ("中证500", "small", FAST),
    "512100": ("中证1000", "small", FAST),
    "563300": ("中证2000", "small", FAST),
    "515080": ("中证红利", "dividend", DIP),
    "510150": ("消费80", "consumer", DIP),
    "588000": ("科创50", "innovation", SLOW),
    "588200": ("科创芯片", "innovation", SLOW),
    "589680": ("科创综指", "innovation", SLOW),
    "159780": ("双创50", "innovation", FAST),
    "159781": ("双创50", "innovation", FAST),
    "515880": ("通信", "telecom", SLOW),
    "512400": ("有色金属", "metals", SLOW),
    "159740": ("恒生科技", "hk", SLOW),
    "159842": ("证券", "broker", FAST),
}
QUARTER = 60
MONTH = 20
HALF_MONTH = 10
RECOVERY = 3  # 企稳超过前三日最高收盘
DIP_DEPTH = 0.08  # 与波段审计共用 8% 的回撤尺度
YEAR = 243
BUDGET = 0.30  # 与 D30 相同的单标的入场预算
CAPACITY = 0.01  # 订单数量上限为此前 20 日成交手数中位数的 1%
LOT = 100


@dataclass(frozen=True)
class Feature:
    weight: float
    capacity: int
    strength: float


@dataclass
class Asset:
    code: str
    bars: dict[str, dict]
    features: dict[str, Feature]
    events: dict[str, dict[str, str]]


def feature(series: list[dict], changes: list[float], i: int) -> Feature:
    sigma = stdev(changes[i - QUARTER : i]) * sqrt(YEAR)
    size = min(1.0, BUDGET / sigma) if sigma else 1.0
    lots = median(b["volume"] for b in series[i - MONTH + 1 : i + 1])
    momentum = series[i]["close"] / series[i - QUARTER]["close"] - 1
    return Feature(size, int(lots * CAPACITY) * LOT, momentum / sigma if sigma else 0.0)


def _rules(series: list[dict], prices: list[float], i: int) -> dict[str, tuple[bool, bool]]:
    close = prices[i]
    recent = series[i - MONTH : i]
    quarter = series[i - QUARTER : i]
    ma20 = fmean(prices[i - MONTH + 1 : i + 1])
    ma60 = fmean(prices[i - QUARTER + 1 : i + 1])
    low10 = min(b["low"] for b in recent[-HALF_MONTH:])
    low20 = min(b["low"] for b in recent)
    reclaim = prices[i - 1] <= fmean(prices[i - MONTH : i]) and close > ma20
    washed = min(prices[i - HALF_MONTH : i]) <= max(prices[i - QUARTER : i]) * (1 - DIP_DEPTH)
    recovering = close > max(prices[i - RECOVERY : i])
    return {
        FAST: (close > max(b["high"] for b in recent), close < low10),
        SLOW: (close > max(b["high"] for b in quarter), close < low20),
        DIP: (reclaim and close > ma60, close < ma60 or close < low10),
        REBOUND: (washed and recovering and close < ma60, close >= ma60 or close < low10),
    }


def build_asset(code: str, bars: list[dict], series: list[dict], native: list[dict] | None) -> Asset:
    """价格序列已用生效分红和折算衔接。正式信号由外部传入，不对缺失份额作未来回填。"""
    if code not in PROFILE or [b["date"] for b in bars] != [b["date"] for b in series]:
        raise ValueError("标的或价格日历错误")
    prices = [b["close"] for b in series]
    changes = [y / x - 1 for x, y in zip(prices, prices[1:])]
    features = {}
    events: dict[str, dict[str, str]] = {r: {} for r in METHODS}
    active: set[str] = set()
    for i in range(QUARTER, len(series)):
        day = series[i]["date"]
        features[day] = feature(series, changes, i)
        for rule, (entry, exit_now) in _rules(series, prices, i).items():
            if rule in active and exit_now:
                events[rule][day] = "SELL"
                active.remove(rule)
            elif rule not in active and entry:
                events[rule][day] = "BUY"
                active.add(rule)
    if native is not None:
        events[NATIVE] = {t["date"]: t["action"] for t in native if t["date"] in features}
    return Asset(code, {b["date"]: b for b in bars}, features, events)
