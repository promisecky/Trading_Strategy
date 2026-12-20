"""样本外推的反例。用另外 14 只 ETF 分别替换科创50，同日只计一次，避免重复统计暴跌。"""

from __future__ import annotations

from statistics import fmean, median

from universe import HALTS

from portfolio.analysis.focus.breadth import DEFENSIVE
from portfolio.analysis.focus.ownership import FUNDS
from portfolio.analysis.focus.profiles import MONTH
from portfolio.analysis.focus.refine import INCOME, SMALL, TECH
from portfolio.analysis.research.prices import audit_window, continuous

PEERS = 14
PRE_END = "2021-12-31"


def prices(data: dict) -> tuple[list[str], dict[str, dict[str, dict]]]:
    days = [b["date"] for b in data["market"]]
    result = {}
    for c, seq in data["bars"].items():
        in_range = [d for d in days if d >= seq[0]["date"] and (c, d) not in HALTS]
        audit_window(seq, in_range)
        result[c] = {b["date"]: b for b in continuous(seq)}
    if len(set(result) - set(FUNDS)) != PEERS:
        raise ValueError("替代池缺失")
    return days, result


def _changes(prices: dict[str, dict[str, dict]], prev: str, d: str) -> dict[str, float]:
    return {c: seq[d]["close"] / seq[prev]["close"] - 1 for c, seq in prices.items() if d in seq and prev in seq}


def _match(days: list[str], px: dict[str, dict[str, dict]], depth: float) -> tuple[list, list[int]]:
    candidates = []
    core = []
    for i in range(1, len(days)):
        changes = _changes(px, days[i - 1], days[i])
        if changes.get(SMALL, 0) > -depth or INCOME not in changes:
            continue
        if changes.get(TECH, 0) <= -depth:
            core.append(i)
        matches = [c for c, v in changes.items() if c not in FUNDS and v <= -depth]
        if matches:
            candidates.append((i, matches, changes[INCOME] <= -DEFENSIVE))
    return candidates, core


def _bucket(rows: list[dict]) -> dict:
    summary = {}
    for label, flag in (("hit", True), ("other", False)):
        gains = [r["gain"] for r in rows if r["hit"] == flag]
        summary[label] = {
            "count": len(gains),
            "wins": sum(v > 0 for v in gains),
            "mean": fmean(gains) if gains else None,
            "median": median(gains) if gains else None,
        }
    return summary


def peers(days: list[str], px: dict[str, dict[str, dict]], depth: float) -> dict:
    """只用于事件检验，不报可交易收益。排除未来重叠窗口也只限此处的事后隔离检验。"""
    candidate, core = _match(days, px, depth)
    rows = []
    ready = 0
    for i, codes, hit in candidate:
        if i < ready or i + MONTH + 1 >= len(days) or any(abs(j - i) < MONTH for j in core):
            continue
        entry, exit_date = days[i + 1], days[i + MONTH + 1]
        # 不允许因为交易缺价而悄悄改变组合分母。
        if any(entry not in px[c] or exit_date not in px[c] for c in [SMALL, *codes]):
            continue
        gains = {c: px[c][exit_date]["open"] / px[c][entry]["open"] - 1 for c in [SMALL, *codes]}
        gain = (gains[SMALL] + fmean(gains[c] for c in codes)) / 2
        rows.append({"date": days[i], "exit": exit_date, "codes": codes, "hit": hit, "gain": gain})
        ready = i + MONTH
    return {"rows": rows, "both": _bucket(rows), "early": _bucket([r for r in rows if r["exit"] <= PRE_END])}
