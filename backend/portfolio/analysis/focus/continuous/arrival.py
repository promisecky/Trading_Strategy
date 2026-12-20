"""保留份额所属日并等待数据齐备。2025-04-07 科创买点在错配一天时变成卖点。

信号在原经济日期计算，迟到时只能使用已完整到达的前缀。小盘、科创涉及
互相确认，共用同一进度。解锁同一天内的一买一卖只保留净意图，避免补做过期交易。
"""

from __future__ import annotations

from dataclasses import replace

from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.profiles import NATIVE, Asset, feature
from portfolio.analysis.focus.refine import BUY, SELL, SMALL, TECH, Events
from portfolio.analysis.research.prices import continuous


def deliveries(dates: list[str], delays: dict[str, int]) -> dict[str, str]:
    """延迟以决策日为键，单位为额外交易日。后一日完整到达不能越过前一日缺口。"""
    if dates != sorted(set(dates)) or delays.keys() - set(dates):
        raise ValueError("到账日期错误")
    result = {}
    fence = 0
    for i, d in enumerate(dates):
        wait = delays.get(d, 0)
        if type(wait) is not int or wait < 0:
            raise ValueError("信息不可提前或使用非整数时延")
        fence = max(fence, i + wait)
        if fence < len(dates):
            result[d] = dates[fence]
    return result


def _intents(events: Events, release: dict[str, str], a: Asset) -> dict[str, str]:
    """将最新的已知方向与上次释放后的方向比较。停牌或无法报价时继续等。"""
    pending = ""
    result = {}
    released = False
    for source, d in release.items():
        if source in events:
            pending = source
        if not pending or d not in a.features:
            continue
        if events[pending] not in (BUY, SELL):
            raise ValueError("信号方向异常")
        result[d] = pending
        pending = ""
    net = {}
    for d, s in result.items():
        want = events[s] == BUY
        if want != released:
            net[d] = s
            released = want
    return net


def _move(a: Asset, origins: dict[str, str]) -> Asset:
    # 重新计算决定日风险预算。不能沿用当日尚未到达的共振信息。
    bars = continuous(list(a.bars.values()))
    changes = [y["close"] / x["close"] - 1 for x, y in zip(bars, bars[1:])]
    index = {b["date"]: i for i, b in enumerate(bars)}
    events = {}
    features = a.features.copy()
    for d, s in origins.items():
        events[d] = a.events[NATIVE][s]
        if d != s and events[d] == BUY:
            src = feature(bars, changes, index[s])
            current = feature(bars, changes, index[d])
            scale = a.features[s].weight / src.weight
            features[d] = replace(features[d], weight=current.weight * scale)
    return replace(a, features=features, events={**a.events, NATIVE: events})


def postpone(assets: Assets, dates: list[str], delays: dict[str, int]) -> tuple[Assets, dict[str, dict[str, str]]]:
    release = deliveries(dates, delays)
    result = assets.copy()
    origins = {}
    for c in (SMALL, TECH):
        a = assets[c]
        origins[c] = _intents(a.events[NATIVE], release, a)
        result[c] = _move(a, origins[c])
    return result, origins
