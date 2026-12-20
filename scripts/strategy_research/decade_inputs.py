"""复核三只的上市日、成交单位及缺失区间。以中证1000第一年开始的真实行情重建信号。"""

from __future__ import annotations

from dataclasses import replace

from selection import Candidates
from universe import LAST, SPECIAL, checked_assets

from base.analysis.strategy.router import _inject_percentile
from base.analysis.strategy.zz import run_zz_strategy
from portfolio.analysis.focus.profiles import LOT, NATIVE, Asset
from portfolio.analysis.focus.refine import INCOME, SMALL, TECH

DIGEST_V5 = "89bbb4979739e094018a753b6878ae58dab844cde6df149015443f588e1e308a"
BEGIN = "2016-12-15"
FIRST_SHARE = "2021-09-01"
LISTED = {SMALL: "2016-11-04", INCOME: "2019-12-27", TECH: "2020-11-16"}


def verify(data: dict) -> dict:
    if {c for c, seq in data["bars"].items() if seq} != set(LISTED):
        raise ValueError("快照品种异常")
    coverage = {}
    for c, first in LISTED.items():
        seq = data["bars"][c]
        if seq[0]["date"] != first or seq[-1]["date"] != LAST:
            raise ValueError("首尾行情不全")
        for b in seq:
            units = b.get("check_units")
            if type(units) is not int or units <= 0 or abs(b["volume"] * LOT - units) >= LOT:
                raise ValueError(f"{c} 双源成交单位或数量不符")
            if (b["date"] < FIRST_SHARE) != (b["shares"] is None):
                raise ValueError(f"{c} 份额覆盖异常")
        coverage[c] = {
            "first": first,
            "last": seq[-1]["date"],
            "bars": len(seq),
            "max_volume_gap": max(abs(b["volume"] * LOT - b["check_units"]) for b in seq),
        }
    return coverage


def history(data: dict) -> tuple[dict[str, Asset], list[str], dict]:
    """只延长中证1000的起算日。其余输入遵循已冻结口径，缺失份额保持为空。"""
    source = Candidates(data)
    assets = checked_assets(data, source, native_from=SPECIAL)
    a = assets[SMALL]
    rows = _inject_percentile(source.rows[SMALL], source.tp, source.mp)
    trades = run_zz_strategy(rows, trade_start=min(a.features))["trades"]
    native = {t["date"]: t["action"] for t in trades}
    if {d: v for d, v in native.items() if d >= SPECIAL} != a.events[NATIVE]:
        raise ArithmeticError("延长历史改变了中证1000共同期信号")
    assets[SMALL] = replace(a, events={**a.events, NATIVE: native})
    calendar = [d for d in source.dates if d >= BEGIN]
    if calendar[0] != BEGIN:
        raise ValueError("十年起点缺失")
    records = {c: source.stable[c] for c in (TECH, INCOME)}
    records[SMALL] = trades
    return assets, calendar, records


def observations(data: dict) -> dict:
    """导出逐日分析输入，区分信号日、份额所属日和真实收盘价。"""
    source = Candidates(data)
    result = {}
    columns = (
        "date",
        "close",
        "change_pct",
        "volume_ratio",
        "price_position",
        "trade_direction",
        "shares_yi",
        "shares_delta_yi",
        "share_prob",
    )
    for c in LISTED:
        rows = source.rows[c]
        result[c] = [
            {
                **{k: row.get(k) for k in columns},
                "raw_close": data["bars"][c][i]["close"],
                "shares_date": rows[i - 1]["date"] if i and row.get("shares_yi") is not None else None,
            }
            for i, row in enumerate(rows)
        ]
    return result
