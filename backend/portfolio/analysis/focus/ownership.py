"""穿透持仓的时点核查。2024-06 的重复股票代码不能按多条仓位相加。

用季度公告核对总份额和重仓股。半年报、年报明细只用于事后解释，
持仓重合按同一股票较小的净值权重汇总，舍入到零的小仓位无法恢复。
"""

from __future__ import annotations

from datetime import date
from itertools import combinations
from math import isfinite
from statistics import median

from portfolio.analysis.focus.refine import INCOME, SMALL, TECH

BPS = 10_000
BPS_PER_PERCENT = 100
HUNDRED_MILLION = 100_000_000  # 行情库以亿份为单位
SHARE_TOLERANCE = 100  # 原份额源按百份舍入
TOP = 10
FUNDS = (SMALL, TECH, INCOME)
QUARTERS = 21  # 2021Q3 至 2026Q3
HALVES = 11  # 2021H1 至 2026H1
MIN_EQUITY = 9000  # 三只跟踪型产品，仅用作输入完整性报警


def weights(rows: list) -> dict[str, int]:
    """仅接收明确权重。保留零权重，不对同股的缺失项复用另一行的数值。"""
    result = {}
    for code, _, weight, *_ in rows:
        if weight is None:
            continue
        if len(code) != 6 or not code.isdigit() or code in result:
            raise ValueError(f"{code} 证券代码无效或有效权重重复")
        if type(weight) is not int or not 0 <= weight <= BPS:
            raise ValueError("股票权重异常")
        result[code] = weight
    return result


def latest(reports: list[dict], day: str) -> dict | None:
    """只使用信号日之前已公告的最近报告期，不由旧报告的晚公告覆盖新报告。"""
    return max((r for r in reports if r["published"] < day), key=lambda r: r["period"], default=None)


def _period(row: dict) -> str:
    period = date.fromisoformat(row["period"])
    if date.fromisoformat(row["published"]) <= period:
        raise ValueError("定期报告公告日异常")
    return period.isoformat()


def check_total(report: dict, bars: list[dict]) -> dict:
    period = _period(report)
    bar = next((b for b in reversed(bars) if b["date"] <= period), None)
    total = report["total"]
    if not bar or not bar["shares"] or not isfinite(bar["shares"]) or total <= 0 or not isfinite(total):
        raise ValueError("季末份额缺失")
    gap = abs(round(bar["shares"] * HUNDRED_MILLION) - total)
    top = weights(report["top"])
    sectors = report["sectors"]
    if set(sectors) != set("BCJ") or min(sectors.values()) < 0 or sum(sectors.values()) > BPS:
        raise ValueError("季报行业数据异常")
    if gap >= SHARE_TOLERANCE or len(top) != TOP or len(report["top"]) != TOP or not 0 < sum(top.values()) <= BPS:
        raise ValueError(f"{period} 季末份额或前十大异常")
    return {
        "date": bar["date"],
        "gap": gap,
        "period": period,
        "published": report["published"],
        "top10": sum(top.values()) / BPS_PER_PERCENT,
        "largest": max(top.values()) / BPS_PER_PERCENT,
        "sectors": {k: v / BPS_PER_PERCENT for k, v in report["sectors"].items()},
    }


def _series(facts: dict, code: str, bars: list[dict]) -> tuple[dict, dict]:
    quarters = {r["period"]: r for r in facts["quarterly"] if r["code"] == code}
    halves = facts["holdings"][code]
    ends = [f"{y}-{d}" for y in range(2021, 2027) for d in ("03-31", "06-30", "09-30", "12-31")]
    expected = [d for d in ends if "2021-09-30" <= d <= "2026-09-30"]
    half_ends = [d for d in ends if d.endswith(("06-30", "12-31")) and d <= "2026-06-30"]
    if (
        len(quarters) != QUARTERS
        or sorted(quarters) != expected
        or len(halves) != HALVES
        or sorted(s["period"] for s in halves) != half_ends
    ):
        raise ValueError(f"{code} 报告期缺失")
    checks = [check_total(quarters[d], bars) for d in sorted(quarters)]
    positions = {}
    excluded = 0
    for sheet in halves:
        period = _period(sheet)
        w = weights(sheet["rows"])
        if period in positions or not MIN_EQUITY <= sum(w.values()) <= BPS:
            raise ValueError(f"{period} 权重合计或报告期异常")
        if period in quarters:
            top = weights(quarters[period]["top"])
            if any(w.get(k) != v for k, v in top.items()) or max(
                (v for k, v in w.items() if k not in top), default=0
            ) > min(top.values()):
                raise ValueError(f"{code} {period} 两来源重仓股不一致")
        positions[period] = w
        excluded += len(sheet["rows"]) - len(w)
    return {"checks": checks, "excluded": excluded, "median_top10": median(r["top10"] for r in checks)}, positions


def ownership(facts: dict, bars: dict[str, list[dict]]) -> dict:
    if len(facts["quarterly"]) != QUARTERS * len(FUNDS):
        raise ValueError("季度数异常")
    checks = {}
    positions = {}
    for c in FUNDS:
        checks[c], positions[c] = _series(facts, c, bars[c])
    overlap = {}
    for a, b in combinations(FUNDS, 2):
        if positions[a].keys() != positions[b].keys():
            raise ValueError("半年期末未对齐")
        ledger = {}
        for d, x in positions[a].items():
            y = positions[b][d]
            ledger[d] = sum(min(v, y.get(i, 0)) for i, v in x.items()) / BPS_PER_PERCENT
        overlap[a + "-" + b] = {"history": ledger, "median": median(ledger.values())}
    return {"funds": checks, "overlap": overlap}


def exposure(book: dict, bars: dict[str, dict[str, dict]], reports: list[dict]) -> dict:
    """按收盘市值估算已披露前十大敞口。同名股票合并，缺季报不填零，区分未覆盖天数。"""
    by_code = {c: [r for r in reports if r["code"] == c] for c in FUNDS}
    marks: dict[str, float] = {}
    missing = 0
    peak: dict = {"max": 0.0}
    for d, day in zip(book["dates"], book["ledger"]):
        names: dict[str, float] = {}
        used = {}
        for c, n in day["units"].items():
            if d in bars[c]:
                marks[c] = bars[c][d]["close"]
            report = latest(by_code[c], d)
            if report is None:
                missing += 1
                break
            used[c] = report["period"]
            share = n * marks[c] / day["value"]
            for stock, weight in weights(report["top"]).items():
                names[stock] = names.get(stock, 0.0) + weight * share / BPS
        else:
            if names and max(names.values()) > peak["max"]:
                leader = max(names, key=lambda k: names[k])
                peak = {"date": d, "stock": leader, "max": names[leader], "periods": used}
    return {**peak, "missing_days": missing}
