"""把每日资金、交易原因和未复权 K 线按交易日期连接。年度收益继承上年持仓。"""

from __future__ import annotations

from datetime import date
from math import sqrt
from statistics import fmean, stdev

from portfolio.analysis.focus.continuous.attribution import attribute, cycles
from portfolio.analysis.focus.domestic.account_risk import episodes, rounds_by_asset
from portfolio.analysis.focus.domestic.history import BOND, GOLD
from portfolio.analysis.focus.domestic.policy import TREND
from portfolio.analysis.focus.profiles import MONTH, YEAR
from portfolio.analysis.focus.refine import BUY, INCOME, SMALL, TECH, WEEK, recent_buys
from portfolio.analysis.research.prices import continuous
from portfolio.v10.analysis.explain import explain_order
from portfolio.v10.analysis.leader import LABELS, VERSION, Leader
from portfolio.v10.analysis.model import NAMES, PLAN, Replay
from portfolio.v10.analysis.r32 import VERSION as CANDIDATE_VERSION
from portfolio.v10.analysis.r32 import Candidate
from portfolio.v10.analysis.sell_results import realized_sales, trade_key

DAYS_PER_YEAR = 365.25
PCT = 100


def reason(r: Replay, c: str, d: str, side: str) -> str:
    if isinstance(r, Candidate) and c in (BOND, SMALL, TECH) and (c, d) in r.reasons:
        return r.reasons[c, d].replace("pp", "价格位置 ").replace("sp", "份额评分 ").replace("vr", "量比 ")
    if isinstance(r, Leader) and (c, d) in r.reasons and (c.endswith("+") or c == GOLD):
        return r.reasons[c, d]
    if c == INCOME:
        return "深跌后突破前三日收盘，尚在60日线下" if side == BUY else "回到60日线或跌破前十日低点"
    if c == BOND:
        return "国债长期底仓定期检查"
    if c == GOLD:
        return "收盘超过200日均线上轨" if side == BUY else "收盘不高于200日均线下轨"
    note = r.reasons.get((c, d), "")
    if side == BUY and c == TECH:
        note += " · 近10日小盘确认"
    if side == BUY and c == SMALL:
        note += " · 科创确认" if d in recent_buys(r.raw_tech, r.calendar, WEEK) else " · 独立入场"
    return note.replace("pp", "价格位置 ").replace("sp", "份额评分 ").replace("vr", "量比 ")


def bars(r: Replay, c: str) -> list[dict]:
    raw = list(r.assets[c].bars.values())
    series = continuous(raw)
    px = [x["close"] for x in series]
    result = []
    for i, b in enumerate(raw):
        row = {key: b.get(key) for key in ("date", "open", "close", "low", "high", "volume", "dps", "split")}
        row["adj"] = px[i]
        if c == GOLD and i >= TREND - 1:
            ma = fmean(px[i + 1 - TREND : i + 1])
            vol = stdev(px[j] / px[j - 1] - 1 for j in range(i + 1 - MONTH, i + 1))
            row.update(upper=round(ma * (1 + vol), 6), lower=round(ma * (1 - vol), 6))
        result.append(row)
    return result


def _summary(r: Replay, held: list[dict]) -> dict:
    b = r.book
    days = b["dates"]
    nav = b["nav"]
    yrs = (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days / DAYS_PER_YEAR
    ret = [y / x - 1 for x, y in zip(nav, nav[1:])]
    sigma = stdev(ret) if len(ret) > 1 else 0.0
    all_ret = [0.0, *ret]
    done = [x for x in held if x["exit"]]
    draw = episodes(days, nav)
    return {
        "total": PCT * (nav[-1] - 1),
        "cagr": PCT * (nav[-1] ** (1 / yrs) - 1) if yrs else None,
        "sharpe": sqrt(YEAR) * fmean(all_ret) / stdev(all_ret) if sigma else None,
        "volatility": PCT * sqrt(YEAR) * sigma if len(ret) > 1 else None,
        "drawdowns": draw,
        "longest": max((x["sessions"] for x in draw), default=0),
        "fees": sum(t["fee"] for t in b["trades"]),
        "closed": len(done),
        "wins": sum(x["profit"] > 0 for x in done),
        "avg": PCT * fmean(x["exposure"] for x in b["ledger"]),
        "max": PCT * max(x["exposure"] for x in b["ledger"]),
    }


def _series(r: Replay, attribution: list[dict]) -> tuple[list[dict], dict]:
    b = r.book
    peak = anchor = high = 1.0
    annual: dict = {}
    rows = []
    for i, (d, v, row) in enumerate(zip(b["dates"], b["nav"], b["ledger"])):
        y = d[:4]
        if y not in annual:
            anchor = high = b["nav"][i - 1] if i else 1.0
            annual[y] = {"dd": 0.0, "profit": 0.0, "funds": dict.fromkeys(r.pool, 0.0)}
        peak, high = max(v, peak), max(v, high)
        dd = PCT * (v / peak - 1)
        part = annual[y]
        part["dd"] = min(part["dd"], PCT * (v / high - 1))
        part["total"] = PCT * (v / anchor - 1)
        part["profit"] = (v - anchor) * r.initial
        for c, value in attribution[i]["pnl"].items():
            part["funds"][c] += value
        rows.append({"date": d, "nav": v, "drawdown": dd, **row})
    return rows, annual


def _positions(r: Replay, held: list[dict]) -> list[dict]:
    dates = r.book["dates"]
    ledger = r.book["ledger"][-1]
    positions = []
    for item in held:
        if item["exit"]:
            continue
        code = item["code"]
        units = ledger["units"][code]
        quoted = max(d for d in r.assets[code].bars if d <= dates[-1])
        price = r.assets[code].bars[quoted]["close"]
        positions.append(
            {
                "code": code,
                "entry": item["entry"],
                "days": len(dates) - dates.index(item["entry"]),
                "price": price,
                "priced": quoted,
                "units": units,
                "value": units * price,
                "weight": PCT * units * price / ledger["value"],
                "profit": item["profit"],
                "return_pct": item["return_pct"],
            }
        )
    return positions


def report(r: Replay) -> dict:
    b = r.book
    pnl = attribute(b, r.assets, r.initial)
    held = cycles(b, r.assets, pnl)
    dates, years = _series(r, pnl)
    orders = sorted([*b["trades"], *b["missed"]], key=lambda t: (t["date"], t["sequence"]))
    sales = realized_sales(b, r.assets)
    return {
        "version": CANDIDATE_VERSION if isinstance(r, Candidate) else VERSION if isinstance(r, Leader) else PLAN.name,
        "initial": r.initial,
        "names": {**LABELS, BOND: NAMES[BOND]}
        if isinstance(r, Candidate)
        else LABELS
        if isinstance(r, Leader)
        else NAMES,
        "summary": _summary(r, held),
        "daily": dates,
        "years": years,
        "cycles": held,
        "positions": _positions(r, held),
        "funds": rounds_by_asset(b, r.assets, held),
        "orders": [
            {
                **t,
                "realized": sales.get(trade_key(t)) if t.get("price") else None,
                "details": explain_order(r, t),
                "reason": reason(r, t["code"], t["signal"], t["action"]),
            }
            for t in orders
        ],
    }
