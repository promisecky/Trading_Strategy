"""组合的持仓结构试验。2024-06-27 科创与小盘同买却一亏一盈，不能假定可相互对冲。

用季报约束单笔头部股预算，另用科创价格回撤检验资金信号依赖度。
红利在 2024 年 8 月也曾亏损，常持对照不视为无风险现金。只改变离线组合副本。
"""

from __future__ import annotations

from dataclasses import replace
from itertools import combinations
from statistics import fmean, stdev

from portfolio.analysis.focus.ownership import BPS, FUNDS, latest, weights
from portfolio.analysis.focus.profiles import DIP_DEPTH, HALF_MONTH, NATIVE, QUARTER, REBOUND, YEAR, Asset
from portfolio.analysis.focus.refine import BUY, HIGH, INCOME, LOW, MUTUAL, SMALL, TECH, Design, adjust, confirm
from portfolio.analysis.research.prices import continuous

CAPS = (0.02, 0.025, 0.03)  # 新订单中单一股票对组合净值的预算估算
DEPTHS = (0.06, DIP_DEPTH, 0.10)  # 以前轮 8% 波段作为中心，邻域反例
SHOCK = -0.02  # 中证1000单日急跌时，记录其余两只是否共同下跌
DYNAMIC = Design(breadth=HALF_MONTH, budget=MUTUAL)
Assets = dict[str, Asset]


def limit_order(asset: Asset, reports: list[dict], cap: float) -> Asset:
    """只对新买单的名义额度作限制，已持仓和其他产品的同一只股票不随之调整。"""
    if not 0 < cap <= HIGH:
        raise ValueError("穿透预算异常")
    own = [r for r in reports if r["code"] == asset.code]
    features = {}
    for d, f in asset.features.items():
        report = latest(own, d)
        if report is None:
            features[d] = f
            continue
        top = max(weights(report["top"]).values()) / BPS
        features[d] = replace(f, weight=min(f.weight, cap / (top * HIGH)))
    return replace(asset, features=features)


def joint(assets: Assets, start_date: str, depth: float) -> Assets:
    """科创响应已有小盘信号，按同期价格确认，不单独读取科创份额。"""
    if not 0 < depth < 1:
        raise ValueError("回撤阈值异常")
    tech = assets[TECH]
    series = continuous(list(tech.bars.values()))
    prices = [b["close"] for b in series]
    eligible = {
        b["date"]
        for i, b in enumerate(series)
        if i >= QUARTER and b["date"] >= start_date and prices[i] <= (1 - depth) * max(prices[i - QUARTER + 1 : i + 1])
    }
    events = confirm(assets[SMALL].events[NATIVE], eligible)
    if events.keys() - tech.bars.keys():
        raise ValueError("跨标的信号日缺少科创报价")
    return {**assets, TECH: replace(tech, events={**tech.events, NATIVE: events})}


def _smaller(asset: Asset) -> Asset:
    reduced = {d: replace(f, weight=f.weight * LOW / HIGH) for d, f in asset.features.items()}
    return replace(asset, features=reduced)


def alternatives(assets: Assets, dates: list[str], reports: list[dict], start_date: str) -> dict[str, Assets]:
    """所有版本复用同一档位上限，20% 时按原始波动率缩放。"""
    main = adjust(assets, dates, DYNAMIC)
    result = {
        "dynamic": main,
        "unfiltered": adjust(assets, dates, Design(budget=MUTUAL)),
        "tech20": {**main, TECH: replace(_smaller(assets[TECH]), events=main[TECH].events)},
    }
    for cap in CAPS:
        result[f"cap{round(cap * BPS)}"] = {c: limit_order(a, reports, cap) for c, a in main.items()}
    for depth in DEPTHS:
        followed = joint(assets, start_date, depth)
        result[f"joint{round(depth * 100)}"] = adjust(followed, dates, Design(budget=MUTUAL))
        if depth == DIP_DEPTH:
            result["joint20"] = {c: _smaller(a) for c, a in followed.items()}
    red = main[INCOME]
    for name, events in (
        ("red_native", red.events[NATIVE]),
        ("red_hold", {d: BUY for d in red.features}),
        ("red_off", {}),
    ):
        result[name] = {**main, INCOME: replace(red, events={**red.events, REBOUND: events})}
    return result


def aligned(assets: Assets, dates: list[str]) -> dict[str, dict[str, float]]:
    """任一端缺价即丢弃该段，包括停牌复牌跨日，避免三日变化与单日变化做相关。"""
    px = {c: {p["date"]: p["close"] for p in continuous(list(a.bars.values()))} for c, a in assets.items()}
    return {
        d: {c: x[d] / x[prev] - 1 for c, x in px.items()}
        for prev, d in zip(dates, dates[1:])
        if all(prev in x and d in x for x in px.values())
    }


def risk_summary(assets: Assets, dates: list[str]) -> dict:
    returns = aligned(assets, dates)
    shock = [r for r in returns.values() if r[SMALL] <= SHOCK]
    if not shock:
        raise ValueError("无小盘压力样本")
    stats = {}
    for c in FUNDS:
        daily = [r[c] for r in returns.values()]
        stats[c] = {
            "vol": stdev(daily) * YEAR**0.5,
            "mean_on_shock": fmean(r[c] for r in shock),
            "losses": sum(r[c] < 0 for r in shock),
        }
    correlations = {}
    for a, b in combinations(FUNDS, 2):
        x = [r[a] for r in returns.values()]
        y = [r[b] for r in returns.values()]
        mx, my = fmean(x), fmean(y)
        cov = sum((u - mx) * (v - my) for u, v in zip(x, y)) / (len(x) - 1)
        correlations[a + "-" + b] = cov / (stdev(x) * stdev(y))
    return {"sessions": len(returns), "shocks": len(shock), "stats": stats, "correlation": correlations}
