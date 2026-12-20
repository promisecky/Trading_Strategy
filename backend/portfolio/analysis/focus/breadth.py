"""广泛抛售事件的探索性复核。2022-04-25 三只同跌，2026-07-13 红利反涨。

事件研究使用次日开盘至第 21 个交易日开盘的等权连续价变化。组合实验另走
现金账本。追加买点只在原规则空闲时触发，20 日内若出现原买点则交回原退出。
"""

from __future__ import annotations

from dataclasses import replace
from statistics import fmean, median

from portfolio.analysis.focus.profiles import MONTH, NATIVE, Asset
from portfolio.analysis.focus.refine import BUY, HIGH, INCOME, LOW, SELL, SMALL, TECH
from portfolio.analysis.focus.structure import Assets, aligned
from portfolio.analysis.research.prices import continuous

DECLINES = (0.03, 0.04, 0.05)  # 两只高波动权益同时下跌，按整数百分点做邻域对照
DEFENSIVE = 0.01  # 约为历史红利日波动量级
LEVELS = (0.0, 0.005, DEFENSIVE, 0.015)
GROWTH = (SMALL, TECH)
INDEX = "000300"


def triggers(
    returns: dict[str, dict[str, float]], depth: float, guard: str | None = INCOME, threshold: float = DEFENSIVE
) -> set[str]:
    if depth <= 0 or threshold < 0:
        raise ValueError("跌幅须使用非负尺度")
    return {
        d for d, r in returns.items() if max(r[SMALL], r[TECH]) <= -depth and (guard is None or r[guard] <= -threshold)
    }


def _add(asset: Asset, raw: Asset, dates: list[str], days: set[str], standalone: bool) -> Asset:
    base = {} if standalone else asset.events[NATIVE]
    events = base.copy()
    features = asset.features.copy()
    live = False
    expiry = None
    for i, d in enumerate(dates):
        if d in base:
            live = base[d] == BUY
            expiry = None
        elif expiry == i:
            events[d] = SELL
            expiry = None
        elif not live and expiry is None and d in days and d in features:
            events[d] = BUY
            f = raw.features[d]
            features[d] = replace(f, weight=f.weight * LOW / HIGH)
            expiry = i + MONTH
    return replace(asset, events={**asset.events, NATIVE: events}, features=features)


def supplement(main: Assets, raw: Assets, dates: list[str], days: set[str], standalone: bool = False) -> Assets:
    """保留原买单，持仓内不加仓。事件入场独立给 20%，避免自我确认后升到 30%。"""
    result = main.copy()
    for c in GROWTH:
        result[c] = _add(main[c], raw[c], dates, days, standalone)
    return result


def event_returns(assets: Assets, dates: list[str], market: list[dict]) -> dict[str, dict[str, float]]:
    changes = aligned(assets, dates)
    index = {b["date"]: b["close"] for b in market}
    for prev, day in zip(dates, dates[1:]):
        if day in changes:
            changes[day][INDEX] = index[day] / index[prev] - 1
    return changes


def _summary(rows: list[dict]) -> dict:
    values = [x["gain"] for x in rows if x["gain"] is not None]
    return {
        "n": len(values),
        "wins": sum(g > 0 for g in values),
        "mean": fmean(values) if values else None,
        "median": median(values) if values else None,
    }


def study_events(assets: Assets, dates: list[str], changes: dict[str, dict[str, float]], depth: float) -> dict:
    opens = {c: {p["date"]: p["open"] for p in continuous(list(assets[c].bars.values()))} for c in GROWTH}
    days = triggers(changes, depth, None)
    rows: list[dict] = []
    ready = 0
    for i, d in enumerate(dates):
        if d not in days:
            continue
        gain = None
        end = i + MONTH + 1
        if end < len(dates) and all(dates[i + 1] in o and dates[end] in o for o in opens.values()):
            gain = fmean(o[dates[end]] / o[dates[i + 1]] - 1 for o in opens.values())
        rows.append({"date": d, "gain": gain, "first": i >= ready, "returns": changes[d]})
        if i >= ready:
            ready = i + MONTH
    stats = {}
    for code in (INCOME, INDEX):
        for label, sample in (("all", rows), ("spaced", [r for r in rows if r["first"]])):
            hit = [r for r in sample if r["returns"][code] <= -DEFENSIVE]
            rest = [r for r in sample if r["returns"][code] > -DEFENSIVE]
            stats[code + "_" + label] = {"hit": _summary(hit), "other": _summary(rest)}
    return {"rows": rows, "stats": stats}
