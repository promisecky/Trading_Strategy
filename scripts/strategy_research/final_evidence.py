"""给出每个成交信号的实际依据和原始观察序列。调整价格仅用于信号，实际成交用未复权价格。"""

from __future__ import annotations

from statistics import fmean, stdev

from final_plans import Sample
from focus import TRIO
from selection import Candidates

from base.analysis.strategy.router import _inject_percentile
from base.analysis.strategy.zz import run_zz_strategy
from portfolio.analysis.focus.continuous.execution import Assets, Pool
from portfolio.analysis.focus.domestic.history import GOLD
from portfolio.analysis.focus.domestic.mandate import DEFENSE, GOLD_RULES, Policy
from portfolio.analysis.focus.domestic.policy import TREND
from portfolio.analysis.focus.profiles import MONTH
from portfolio.analysis.focus.refine import BUY, INCOME, SMALL, TECH, WEEK, recent_buys
from portfolio.analysis.research.prices import continuous

COLUMNS = (
    "date",
    "close_price",
    "change_pct",
    "volume_ratio",
    "price_position",
    "trade_direction",
    "shares_yi",
    "shares_delta_yi",
    "share_prob",
    "_tp",
    "_mp",
)


def source_details(data: dict, s: Sample) -> tuple[dict, dict]:
    candidate = Candidates(data)
    entries = {}
    observations = {}
    for c in TRIO:
        bars = _inject_percentile(candidate.rows[c], candidate.tp, candidate.mp)
        trades = run_zz_strategy(bars, trade_start=s.h.starts[SMALL])["trades"] if c == SMALL else candidate.stable[c]
        if c != INCOME:
            entries.update({(c, t["date"]): t["reason"] for t in trades})
        observations[c] = [
            {**{k: r.get(k) for k in COLUMNS}, "raw_close": b["close"]} for b, r in zip(data["bars"][c], bars)
        ]
    return entries, observations


def gold_lines(a: Assets, p: Pool, plan: Policy) -> dict:
    series = continuous(list(a[GOLD].bars.values()))
    prices = [x["close"] for x in series]
    result = {}
    for i, b in enumerate(series):
        d = b["date"]
        if d not in a[GOLD].events[p[GOLD]]:
            continue
        ma = fmean(prices[i + 1 - TREND : i + 1])
        width = GOLD_RULES[plan.gold][2] * stdev(prices[j] / prices[j - 1] - 1 for j in range(i + 1 - MONTH, i + 1))
        buy = a[GOLD].events[p[GOLD]][d] == BUY
        line = ma * (1 + width if buy else 1 - width)
        if (prices[i] > line) != buy:
            raise ArithmeticError("黄金入场或退出条件不符")
        verb = "高于上轨" if buy else "不高于下轨"
        result[GOLD, d] = f"黄金收盘 {prices[i]:.4f} {verb} {line:.4f}，均线 {ma:.4f}"
    return result


def decisions(s: Sample, plan: Policy, a: Assets, p: Pool, b: dict, data: dict) -> dict:
    reasons, observations = source_details(data, s)
    reasons.update(gold_lines(a, p, plan))
    active = recent_buys(s.h.raw_tech, s.dates, WEEK)
    out = []
    for t in b["trades"] + b["missed"]:
        c, d = t["code"], t["signal"]
        action = t["action"]
        if c == INCOME:
            reason = "十日内深跌，突破前三日收盘且低于六十日均线" if action == BUY else "达到六十日均线或跌破前十日低点"
        elif c == DEFENSE[plan.defense][0]:
            reason = "防守基金定期检查建仓" if action == BUY else "权益入场，防守基金退出"
        else:
            reason = reasons[c, d]
        if action == BUY and c == SMALL:
            start = s.h.starts[TECH]
            stage = "科创预热中" if not start or d < start else ("科创确认" if d in active else "未获科创确认")
            reason += f" / {stage}"
        if action == BUY and c == TECH:
            reason += " / 近十日中证1000确认"
        weight = 100 * a[c].features[d].weight / len(p) if action == BUY else None
        out.append({**t, "reason": reason, "budget_pct": weight})
    return {"orders": sorted(out, key=lambda x: (x["date"], x["sequence"])), "inputs": observations}
