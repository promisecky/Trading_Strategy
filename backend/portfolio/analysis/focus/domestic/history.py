"""场内基金历史。银华日利 2025-12-30 是登记日，场内除息在 31 日。

行情按真实停牌和换份日对齐，成交容量使用过去的成交手数。六个国债收盘和
一个货币基金收盘存在来源分歧，仅作为指定情景估值，并保留两条原始报价。
"""

from __future__ import annotations

from datetime import date
from math import isfinite

from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.profiles import LOT, QUARTER, Asset, feature
from portfolio.analysis.research.prices import continuous

GOLD = "518880"
BOND = "511010"
MONEY = "511880"
US = "513500"
FUNDS = (GOLD, BOND, MONEY, US)
HALT = "2022-03-29"
RESUME = "2022-03-30"
RATIO = 2
RULE = "domestic"
FIELDS = ("open", "close", "high", "low")
DISPUTES = {
    BOND: {"2016-09-28", "2017-03-31", "2017-12-15", "2018-06-26", "2018-08-14", "2018-08-17"},
    MONEY: {"2018-07-16"},
}


def _price(c: str, t: dict, alternate: bool) -> dict:
    d = t["date"]
    q, s = t["q"], t["s"]
    if len(s) != 5 or len(q) != 5 or not all(isfinite(x) and x > 0 for x in [*q, *s]):
        raise ValueError("行情字段或数值非法")
    if q[0] != s[0] or q[2:4] != s[2:4] or abs(q[4] * LOT - s[4]) >= LOT:
        raise ValueError(f"{c} {d} 双源开高低或成交单位冲突")
    if (q[1] != s[1]) != (d in DISPUTES.get(c, set())):
        raise ValueError(f"{c} {d} 未登记的收盘分歧或历史数据变更")
    b = {"date": d, "volume": q[4], "check_units": s[4], **dict(zip(FIELDS, q))}
    b.update({"check_" + k: v for k, v in zip(FIELDS, s)})
    if q[1] != s[1]:
        # 此处没有第三来源定论。账本仅按本次情景复核，禁止把这几日计为双源一致。
        b.update(disputed={"tencent": q[1], "sina": s[1]})
        b["check_close"] = b["close"] = s[1] if alternate else q[1]
    return b


def _events(bars: dict[str, dict], fund: dict) -> None:
    days = list(bars)
    for r in fund["events"]:
        d = r["ex"]
        if not (r["announced"] <= r["registered"] < d <= r["pay"]) or d not in bars:
            raise ValueError("分红日历错误")
        if days.index(d) == 0 or days[days.index(d) - 1] != r["registered"] or "dps" in bars[d]:
            raise ValueError("登记日与除息日不相邻或分红重复")
        if not r["source"].startswith("https://") or len(r["sha256"]) != 64 or not r["dps"] > 0:
            raise ValueError("缺失分红凭据")
        bars[d].update(dps=r["dps"], pay_date=r["pay"])


def _cross(bars: dict[str, dict], fund: dict) -> None:
    split = fund["split"]
    if (split["closed"], split["new"], split["ratio"]) != (HALT, RESUME, RATIO) or HALT in bars:
        raise ValueError("标普500拆分或停牌日冲突")
    if RESUME in bars:
        bars[RESUME]["split"] = RATIO
    for d, _, stop in fund["warnings"]:
        if d in bars and stop:
            bars[d]["no_open"] = True
    if any(not isfinite(v) or v <= 0 or date.fromisoformat(d).isoformat() != d for d, v in fund["nav"].items()):
        raise ValueError("跨境净值异常")


def prepare_funds(data: dict, dates: list[str], alternate: bool = False) -> Assets:
    funds = data["funds"]
    if set(funds) != set(FUNDS) or dates[-1] != data["end"] or dates != sorted(set(dates)):
        raise ValueError("跨资产范围异常")
    result = {}
    for c, f in funds.items():
        items = [_price(c, t, alternate) for t in f["quotes"]]
        bars = {b["date"]: b for b in items}
        expected = [d for d in dates if c != US or d != HALT]
        if len(bars) != len(items) or [d for d in bars if d >= dates[0]] != expected:
            raise ValueError("日历错位、重复或缺价")
        _events(bars, f)
        if c == US:
            _cross(bars, f)
        series = continuous(items)
        returns = [y["close"] / x["close"] - 1 for x, y in zip(series, series[1:])]
        features = {b["date"]: feature(series, returns, i) for i, b in enumerate(series) if i >= QUARTER}
        if dates[0] not in features:
            raise ValueError("缺少上市后的预热行情")
        result[c] = Asset(c, bars, features, {RULE: {}})
    return result
