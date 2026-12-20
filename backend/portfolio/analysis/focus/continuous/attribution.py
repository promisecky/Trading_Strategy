"""逐日损益与多笔成交合并。2020-10 至 2021-12 的小盘持仓不能按开仓年归属全部利润。

按前日市值、当日交易现金流、除息权利和收盘市值重建收益。每次从空仓到清仓算一轮，
避免把续买误记为独立样本，波段审计只对首次买入到最后退出之间的标的价格计算。
"""

from __future__ import annotations

from collections import defaultdict
from math import isclose

from portfolio.analysis.focus.audit import TOL
from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.refine import BUY, SELL
from portfolio.analysis.research.prices import continuous
from portfolio.analysis.research.rounds import audit_rounds


def _cashflow(t: dict) -> float:
    gross = t["quantity"] * t["price"]
    return (-gross if t["action"] == BUY else gross) - t["fee"]


def attribute(book: dict, assets: Assets, initial: int) -> list[dict]:
    """未到账股息在除息日计入收益，到账日仅应收转现金。停牌且未成交的市值不变。"""
    flows: dict[tuple[str, str], float] = defaultdict(float)
    for t in book["trades"]:
        flows[t["date"], t["code"]] += _cashflow(t)
    last: dict[str, float] = {}
    account = float(initial)
    result: list[dict] = []
    for d, row in zip(book["dates"], book["ledger"]):
        pnl = {}
        for c, a in assets.items():
            b = a.bars.get(d)
            n = row["units"].get(c, 0)
            old = last.get(c, 0.0)
            value = b["close"] * n if b else old
            # 折算与分红不得同日发生，已在价格校验中排除。
            dividend = b.get("dps", 0) * (result[-1]["units"].get(c, 0) if result else 0) if b else 0
            pnl[c] = value - old + flows.get((d, c), 0) + dividend
            last[c] = value
        if not isclose(sum(pnl.values()), row["value"] - account, rel_tol=0, abs_tol=TOL):
            raise ArithmeticError(f"{d} 各 ETF 损益合计无法核平")
        result.append({"date": d, "units": row["units"], "pnl": pnl})
        account = row["value"]
    return result


def _paths(assets: Assets, rounds: list[dict]) -> None:
    for c, a in assets.items():
        rows = [r for r in rounds if r["code"] == c]
        if not rows:
            continue
        fills = []
        for r in rows:
            fills.append({"date": r["entry"], "action": BUY})
            if r["exit"]:
                fills.append({"date": r["exit"], "action": SELL})
        path = continuous(list(a.bars.values()))
        checks = audit_rounds(path, list(a.bars), fills, [1.0] * len(path))
        for r, check in zip(rows, checks):
            if (r["entry"], r["exit"]) != (check["entry"], check["exit"]):
                raise ArithmeticError("分单合并的持有区间错位")
            r.update(waves=check["waves"], mdd10=check["underlying_mdd_10_pct"])


def cycles(book: dict, assets: Assets, daily: list[dict]) -> list[dict]:
    opened: dict[str, dict] = {}
    rows = []
    by_day: dict[str, list[dict]] = defaultdict(list)
    for t in book["trades"]:
        by_day[t["date"]].append(t)
    for day in daily:
        d = day["date"]
        for t in by_day[d]:
            c = t["code"]
            if c not in opened:
                r = {
                    "code": c,
                    "entry": d,
                    "exit": None,
                    "signal": t["signal"],
                    "cost": 0.0,
                    "profit": 0.0,
                    "buys": 0,
                    "sells": 0,
                }
                rows.append(r)
                opened[c] = r
            if t["action"] == BUY:
                opened[c]["cost"] -= _cashflow(t)
                opened[c]["buys"] += 1
            else:
                opened[c]["sells"] += 1
        for c in list(opened):
            opened[c]["profit"] += day["pnl"][c]
            if c not in day["units"]:
                opened.pop(c)["exit"] = d
    for r in rows:
        r["return_pct"] = round(100 * r["profit"] / r["cost"], 4)
    _paths(assets, rows)
    return rows
