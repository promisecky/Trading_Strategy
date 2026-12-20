"""组合收盘风险统计。2024 年 1 月小盘标的十日回撤跨出平仓日，不能混作账户亏损。
使用连续账户前高和每日资金，不在年度边界重置回撤，区分深度、修复时间和未修复。
"""

from __future__ import annotations

from datetime import date
from math import sqrt
from statistics import fmean, stdev

from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.profiles import YEAR
from portfolio.analysis.focus.refine import BUY

PERCENT = 100
TAIL = 0.05  # 最差 5% 交易日的平均收益
RECOVERY_SPANS = (YEAR, YEAR * 3)  # 一年、三年的交易日近似
CASH_TOL = 0.01


def episodes(dates: list[str], nav: list[float]) -> list[dict]:
    if len(nav) != len(dates) or not nav or dates != sorted(set(dates)) or min(nav) <= 0 or nav[0] != 1:
        raise ValueError("账户初值或日期错误")
    peak = low = 0
    result = []
    for i, v in enumerate(nav):
        if v < nav[low]:
            low = i
        if v < nav[peak] and i != len(nav) - 1:
            continue
        if low > peak:
            back = v >= nav[peak]
            result.append(
                {
                    "peak": dates[peak],
                    "low": dates[low],
                    "back": dates[i] if back else None,
                    "sessions": i - peak,
                    "calendar": (date.fromisoformat(dates[i]) - date.fromisoformat(dates[peak])).days,
                    "to_low": low - peak,
                    "mdd": round(PERCENT * (nav[low] / nav[peak] - 1), 4),
                    "loss": round(PERCENT * (nav[peak] - nav[low]), 5),
                }
            )
        peak = low = i
    return sorted(result, key=lambda e: e["mdd"])


def rolling(nav: list[float], dates: list[str], n: int) -> dict:
    values = [PERCENT * ((v / nav[i]) ** (YEAR / n) - 1) for i, v in enumerate(nav[n:])]
    i = values.index(min(values))
    return {
        "worst": round(min(values), 3),
        "start": dates[i],
        "end": dates[i + n],
        "best": round(max(values), 3),
        "count": len(values),
        "positive": sum(v > 0 for v in values),
    }


def cash_limits(b: dict, assets: Assets) -> list[dict]:
    index = {d: r for d, r in zip(b["dates"], b["ledger"])}
    events = []
    for t in b["attempts"]:
        d = t["signal"]
        c = t["code"]
        ideal = index[d]["value"] * assets[c].features[d].weight / len(assets)
        if t["budget"] + CASH_TOL < ideal:
            events.append({"code": c, "signal": d, "ideal": round(ideal, 2), "available": round(t["budget"], 2)})
    return events


def simultaneous_lows(b: dict, assets: Assets) -> dict:
    """假设当日开盘交易之后所有存量持仓同时跌至日低，相对过去最高日终净值。
    这是人为压力路径，不是分钟级回撤。无交易日线的持仓沿用引擎的上一估值。
    """
    peak = b["ledger"][0]["value"]
    values = []
    for d, r in zip(b["dates"], b["ledger"]):
        floor = r["value"]
        for c, n in r["units"].items():
            bar = assets[c].bars.get(d)
            if bar:
                floor -= n * (bar["close"] - bar["low"])
        values.append(PERCENT * (floor / peak - 1))
        peak = max(peak, r["value"])
    return {"date": b["dates"][values.index(min(values))], "loss_pct": round(min(values), 4)}


def measures(b: dict, assets: Assets, stats: dict) -> dict:
    nav, ds = b["nav"], b["dates"]
    returns = [v / w - 1 for v, w in zip(nav[1:], nav)]
    path = episodes(ds, nav)
    ledger = b["ledger"]
    use = [x["exposure"] for x in ledger]
    costs = sum(t["fee"] for t in b["trades"])
    downside = sqrt(fmean(min(r, 0) ** 2 for r in returns))
    return {
        "intraday_stress": simultaneous_lows(b, assets),
        "vol": round(PERCENT * stdev(returns) * sqrt(YEAR), 3),
        "calmar": round(stats["cagr"] / -stats["mdd"], 3) if stats["mdd"] else None,
        "sortino": round(fmean(returns) * sqrt(YEAR) / downside, 3) if downside else None,
        "worst_day": [ds[returns.index(min(returns)) + 1], round(PERCENT * min(returns), 4)],
        "best_day": [ds[returns.index(max(returns)) + 1], round(PERCENT * max(returns), 4)],
        "es": round(PERCENT * fmean(sorted(returns)[: max(1, int(len(returns) * TAIL))]), 4),
        "fees": round(costs, 2),
        "max_use": round(PERCENT * max(use), 4),
        "max_day": ds[use.index(max(use))],
        "drawdowns": path,
        "longest": max(path, key=lambda x: x["sessions"]) if path else None,
        "counts": {str(i): sum(len(t["units"]) == i for t in ledger) for i in range(len(assets) + 1)},
        "limits": cash_limits(b, assets),
        "rolling": {str(n): rolling(nav, ds, n) for n in RECOVERY_SPANS if len(ds) > n},
    }


def rounds_by_asset(b: dict, assets: Assets, periods: list[dict]) -> dict:
    result = {}
    for c in assets:
        group = [x for x in periods if x["code"] == c]
        closed = [x for x in group if x["exit"]]
        result[c] = {
            "profit": round(sum(t["profit"] for t in group), 2),
            "closed": len(closed),
            "wins": sum(t["profit"] > 0 for t in closed),
            "open": len(group) - len(closed),
            "days": sum(c in t["units"] for t in b["ledger"]),
            "worst": min((x["return_pct"] for x in closed), default=None),
            "mdd10": min((x["mdd10"] for x in group if x["mdd10"] is not None), default=None),
            "waves": sum(len(x["waves"]) for x in group),
            "bought": sum(t["code"] == c and t["action"] == BUY for t in b["trades"]),
        }
    return result
