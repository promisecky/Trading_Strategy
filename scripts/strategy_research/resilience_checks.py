"""真实输入截断后，从头构建策略。后到的行物理截断或遮蔽，不能只比较预制信号。"""

from __future__ import annotations

from decade_checks import prefix
from decade_inputs import FIRST_SHARE
from focus import TRIO
from launch_inputs import TERMS, History, independent
from launch_metrics import run
from resilience_roll import funded
from resilience_timing import STAGED, delay_map
from selection import truncate

from portfolio.analysis.focus.continuous.arrival import postpone
from portfolio.analysis.focus.continuous.execution import Assets
from portfolio.analysis.focus.continuous.sweep import Sweep, overlay, quotes
from portfolio.analysis.focus.refine import SMALL, TECH

# 申赎开始、停牌折算、恐慌日、份额配对导致方向不同的日期及次日成交。
CUTS = ("2021-09-02", "2022-04-26", "2022-09-05", "2024-02-02", "2025-04-07", "2025-04-08", "2025-04-09", "2026-07-31")


def _redact(data: dict, day: str, lag: int) -> History:
    past = truncate(data, day)
    for c in (SMALL, TECH):
        seq = past["bars"][c]
        last = past["market"][-1 - lag]["date"]
        for i in range(max(len(seq) - lag, 0), len(seq)):
            if seq[i]["date"] <= last:
                continue
            seq[i] = dict(seq[i], shares=None)
            seq[i].pop("share_ratio", None)
    return independent(past, margin_through=past["market"][-lag]["date"])


def _same_orders(whole: Assets, partial: Assets, day: str) -> None:
    for c, rule in TRIO.items():
        expected = {d: s for d, s in whole[c].events[rule].items() if d <= day}
        if expected != partial[c].events[rule]:
            raise ArithmeticError(f"{day}/{c} 原始截断改变历史信号")
        for d in expected:
            if whole[c].features[d] != partial[c].features[d]:
                raise ArithmeticError(f"{day}/{c} 特征使用了迟到信息")


def challenge(
    data: dict, source: dict, strategies: dict[str, Assets], cases: dict, cash: dict, roll: dict
) -> list[str]:
    passed = []
    for d in CUTS:
        # T 收盘最多可见 T-2 份额；停牌使可用行号与市场日不完全一致。
        h = _redact(data, d, 2)
        if h.dates[-1] != d:
            raise ArithmeticError("截断日未覆盖")
        a, origins = postpone(h.assets, h.dates, delay_map(h.dates))
        if any(s >= day for rows in origins.values() for day, s in rows.items() if day > FIRST_SHARE):
            raise ArithmeticError("信号未等待可用份额")
        _same_orders(strategies["wait_1"], a, d)
        b = run(a, h.dates, STAGED)
        prefix(cases["wait_1"]["book"], b)
        past = dict(source, rates=source["rates"][: len(h.dates)])
        layer = overlay(b, quotes(past, h.dates), TERMS.initial, Sweep())
        old = cash["accounts"]["wait_1"]["close"]["layer"]
        for k in ("dates", "rows", "nav"):
            if layer[k] != old[k][: len(h.dates)]:
                raise ArithmeticError(f"{d} 回购使用了未来数据")
        for name, guarded in [("roll_close", False), ("guarded_close", True)]:
            combo = funded(a, h.dates, past, Sweep(), guarded)
            full = roll["wait_1"][name]["book"]
            prefix(full, combo)
            if combo["sweep"] != full["sweep"][: len(h.dates)]:
                raise ArithmeticError("未来数据改写了历史回购")
        combo = funded(a, h.dates, past, Sweep(), False, economical=True)
        prefix(roll["wait_1"]["adaptive_close"]["book"], combo)
        passed.append(d)
    return passed
