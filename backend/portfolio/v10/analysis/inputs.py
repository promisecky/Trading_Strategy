"""收盘增量只接到最后一个连续完整日。融资与份额在下一交易日才消费。
盘中不把尚未收盘的数据用于次日建议。2026-12-21 红利除息，22 日国债除息。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from math import isfinite

from base.config import SENTIMENT_MA_WINDOW
from portfolio.analysis.focus.domestic.history import BOND, _price
from portfolio.analysis.focus.refine import INCOME, SMALL, TECH
from portfolio.analysis.research.prices import continuous
from portfolio.analysis.research.ranks import _rank
from portfolio.v10.analysis.model import FROZEN, NAMES

CHINA = timezone(timedelta(hours=8))
CLOSE = time(15)
AUCTION = time(9, 25)
INDEX = "000300"
INDEX_TOL = 0.011  # 指数报价分别保留两位和三位小数
UNIT_FACTOR = 10  # 拦截亿/万/份、指数金额单位变化，不对异常日自动插值
MAX_GAP = 0.25  # 过滤未处理的折算或单位错位
# 对照基金公告，按场内除息日和每份现金登记。用于日历提示与交叉核验。
ANNOUNCED = {INCOME: ("2026-12-21", 0.02, "2026-12-24"), BOND: ("2026-12-22", 1.1084, "2026-12-25")}


def window(days: list[str], now: datetime) -> dict:
    """以北京时间和实际交易日历判定下一开盘，交易时段禁止沿用昨天的委托。"""
    local = now.astimezone(CHINA)
    today = local.date().isoformat()
    closed = [d for d in days if d < today or (d == today and local.time() >= CLOSE)]
    last = closed[-1] if closed else None
    target = next((d for d in days if not last or d > last), None)
    expiry = datetime.combine(date.fromisoformat(target), AUCTION, CHINA) if target else None
    reason = None
    if not last or not expiry:
        reason = "交易日历尚未覆盖下一次开盘"
    elif local >= expiry:
        reason = "当日开盘已过，请在收盘后更新"
    return {"expected": last, "next": target, "expires": expiry.isoformat() if expiry else None, "blocked": reason}


def _market(packet: dict, row: dict) -> dict:
    prev = row["previous"]
    r = packet["ranks"]
    if prev != r[-1]["date"] or prev != packet["market"][-1]["date"] or row["date"] <= prev:
        raise ValueError("市场增量日期错位")
    if not all(isfinite(v) and v > 0 for v in (row["margin"], row["turnover"])):
        raise ValueError("融资或成交额异常")
    for key, ref in (("margin", r[-2]["margin"]), ("turnover", r[-1]["turnover"])):
        if not 1 / UNIT_FACTOR < row[key] / ref < UNIT_FACTOR:
            raise ValueError("融资或成交额单位跳变")
    if r[-1]["margin"] not in (None, row["margin"]):
        raise ValueError("历史融资数据发生修订")
    r[-1]["margin"] = row["margin"]
    packet["market"][-1]["mp"] = _rank([t["margin"] for t in r])
    r.append({"date": row["date"], "turnover": row["turnover"], "margin": None})
    amounts = [t["turnover"] for t in r]
    means = [
        round(sum(amounts[i - SENTIMENT_MA_WINDOW : i]) / SENTIMENT_MA_WINDOW, 2)
        for i in range(SENTIMENT_MA_WINDOW, len(r) + 1)
    ]
    q, s = row["quotes"][INDEX]["q"], row["quotes"][INDEX]["s"]
    if (
        len(q) != 5
        or len(s) != 5
        or any(not isfinite(v) or v <= 0 for v in q + s)
        or any(abs(x - y) > INDEX_TOL for x, y in zip(q[:4], s[:4]))
    ):
        raise ValueError("沪深300双源不一致")
    return {"date": row["date"], "open": q[0], "close": q[1], "tp": _rank(means), "mp": None}


def _bar(prev: dict, c: str, row: dict) -> dict:
    d = row["date"]
    if prev["date"] != row["previous"]:
        raise ValueError("标的日历错位")
    if c in (SMALL, TECH, INCOME):
        value = row["shares"].get(c)
        if not value or not isfinite(value) or value <= 0 or prev.get("shares") not in (None, value):
            raise ValueError("缺失或修订的前一交易日份额")
        prev["shares"] = value
    current = _price(c, dict(row["quotes"][c], date=d), False)
    event = row["events"].get(c)
    known = ANNOUNCED.get(c)
    if known and known[0] == d and event != list(known[1:]):
        raise ValueError("除息数据与已核实公告不符")
    if event:
        current.update(dps=event[0], pay_date=event[1])
        if not current["dps"] > 0:
            raise ValueError("分红异常")
    if abs(current["open"] / prev["close"] - 1) > MAX_GAP:
        raise ValueError("价格异常跳变，请核对折算")
    continuous([{"date": prev["date"], **{k: prev[k] for k in ("open", "high", "low", "close", "volume")}}, current])
    return current


def extend(packet: dict, rows: list[dict], days: list[str]) -> dict:
    """每次只复制待补字段的最后一行，回放失败不会污染冻结数据。"""
    result: dict = {k: [*v[:-1], v[-1].copy()] for k, v in packet.items() if k in ("market", "ranks")}
    result["bars"] = {c: [*v[:-1], v[-1].copy()] for c, v in packet["bars"].items()}
    expected = [d for d in days if d > FROZEN][: len(rows)]
    if [r["date"] for r in rows] != expected or days != sorted(set(days)):
        raise ValueError("交易日不连续")
    for row in rows:
        seen = datetime.fromisoformat(row["seen"])
        if not seen.tzinfo or seen < datetime.combine(date.fromisoformat(row["date"]), CLOSE, CHINA):
            raise ValueError("缺少有效的收盘后采样时间")
        market = _market(result, row)
        for c in NAMES:
            bars = result["bars"][c]
            prior = bars[-2].get("shares")
            value = row["shares"].get(c)
            if c in (SMALL, TECH, INCOME) and prior and value and not 1 / UNIT_FACTOR < value / prior < UNIT_FACTOR:
                raise ValueError("份额单位跳变")
            bars.append(_bar(bars[-1], c, row))
        result["market"].append(market)
    return result
