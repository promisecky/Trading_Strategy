"""将事前参与量和事后真实日成交比例拆开。2018-07-13 成交量骤减，过去中位数高估可成交性。

只有过去的成交量可以进入排单逻辑。成交日全日份数仅事后统计，不用于当日分配；
逐笔撤去早期信号，检查收益提升是否集中在少数行情。
"""

from __future__ import annotations

from dataclasses import replace

from focus import TRIO
from launch_inputs import History
from launch_metrics import AFTER, EARLY, run, summary

from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.profiles import CAPACITY, LOT

HAIRCUT = 10  # 只给正常成交容量的十分之一，压力假设，不是开盘成交量估计
BASE = 1
STAGED = 3


def participation(book: dict, assets: Assets) -> dict:
    daily = []
    for t in book["trades"]:
        d, c = t["date"], t["code"]
        actual = assets[c].bars[d]["check_units"]
        ratio = t["quantity"] / actual
        daily.append({"date": d, "code": c, "units": actual, "order": t["quantity"], "fraction": ratio})
    return {
        "fills": len(daily),
        "over": sum(x["fraction"] > CAPACITY for x in daily),
        "max": max(daily, key=lambda x: x["fraction"], default=None),
        "daily": daily,
    }


def _exclude(assets: Assets, removed: list[dict]) -> Assets:
    result = assets.copy()
    for t in removed:
        c = t["code"]
        a = result[c]
        rule = TRIO[c]
        events = {d: v for d, v in a.events[rule].items() if d != t["signal"]}
        result[c] = replace(a, events={**a.events, rule: events})
    return result


def _pair(h: History, assets: Assets) -> dict:
    outputs = {}
    for n in (BASE, STAGED):
        book = run(assets, h.dates, n)
        p = participation(book, assets)
        outputs[str(n)] = {**summary(book), "actual_over": p["over"], "peak": p["max"]}
    return outputs


def pressure(h: History, staged: dict) -> dict:
    events = [t for t in staged["attempts"] if EARLY <= t["signal"] < AFTER and t["target"] > t["capacity"]]
    stricter = {}
    for c, a in h.assets.items():
        features = {d: replace(f, capacity=f.capacity // (LOT * HAIRCUT) * LOT) for d, f in a.features.items()}
        stricter[c] = replace(a, features=features)
    return {
        "drop": {t["signal"]: _pair(h, _exclude(h.assets, [t])) for t in events},
        "drop_all": _pair(h, _exclude(h.assets, events)),
        "tight": _pair(h, stricter),
    }
