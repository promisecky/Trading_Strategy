"""后段及反证。改动原始输入要重建信号，删除盈利轮次要重新排单和记账。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from math import log
from random import Random

from decade_checks import modify, prefix
from domestic_checks import _half
from final_plans import CUTOFF, MENU, PRIOR, Sample, play, prepare, sample
from focus import TRIO
from launch_inputs import TERMS, independent
from resilience_timing import CAPITALS, PRESSURE
from study import DRAWS, SEED, SESSIONS, TAIL, metrics

from portfolio.analysis.focus.continuous.execution import Assets, Pool
from portfolio.analysis.focus.domestic.history import GOLD, prepare_funds
from portfolio.analysis.focus.domestic.mandate import Policy
from portfolio.analysis.focus.domestic.policy import HALF, YEAR
from portfolio.analysis.focus.profiles import MONTH
from portfolio.analysis.focus.refine import BUY, SMALL, TECH

# 冲击覆盖份额首段、折算停牌、权益冲突、大回撤、筛选边界与黄金退出。
CUTS = (
    "2018-08-17",
    "2021-12-22",
    "2022-04-29",
    "2022-09-02",
    "2022-09-05",
    "2024-02-01",
    CUTOFF,
    "2025-04-07",
    "2026-05-29",
    "2026-09-18",
)
BLOCKS = (MONTH, HALF, SESSIONS)  # 月、半年、一年长度，检验短区块造成的虚假精度
FIRST_START = 2018
LAST_START = 2025
DROP = (1, 2)
GAPS = (Decimal("1.03"), Decimal("1.07"), Decimal("1.08"), Decimal("1.10"))  # 2026-07-31 跳空约 7.19%
PAUSE = 2  # 开盘再晚一日或信息迟两日


def prefix_checks(data: dict, source: dict, p: Policy, book: dict, old: dict) -> list[str]:
    tested = []
    for day in CUTS:
        short = sample(data, source, day)
        for rule, reference in ((p, book), (PRIOR, old)):
            brief = play(*prepare(short, rule), short.dates)
            prefix(reference, brief)
            if brief["attempts"] != [t for t in reference["attempts"] if t["signal"] <= day]:
                raise ArithmeticError("回填未来数据影响过去预算")
        tested.append(day)
    return tested


def perturbations(s: Sample, data: dict, source: dict) -> dict[str, Sample]:
    results = {"alternate": replace(s, adds=prepare_funds(source, s.dates, alternate=True))}
    for mode in ("absent", "delay", "volume"):
        bars = {c: modify(rows, mode) if c in (SMALL, TECH) else rows for c, rows in data["bars"].items()}
        h = independent(dict(data, bars=bars))
        if h.dates != s.dates:
            raise ArithmeticError("起点不再可比")
        results[mode] = replace(s, h=h)
    return results


def pressure(s: Sample, p: Policy, other: dict[str, Sample]) -> dict:
    ds = s.dates
    a, pool = prepare(s, p)
    half = _half(a)
    results = {}
    cases = {
        "cost": (a, PRESSURE),
        "half": (half, TERMS),
        "later": (a, replace(TERMS, lag=PAUSE)),
        "wait": (prepare(s, p, delay=1)[0], TERMS),
        "wait2": (prepare(s, p, delay=PAUSE)[0], TERMS),
    }
    cases["joint"] = (_half(cases["wait"][0]), replace(PRESSURE, lag=PAUSE))
    for size in CAPITALS:
        if size != TERMS.initial:
            cases[str(size)] = (a, replace(TERMS, initial=size))
    for name, changed in other.items():
        cases[name] = (prepare(changed, p)[0], TERMS)
    for w in (HALF, YEAR):
        cases["ma" + str(w)] = (prepare(s, p, window=w)[0], TERMS)
    for gap in GAPS:
        gap_book = play(a, pool, ds, gap=gap)
        results["gap" + str(gap)] = {**metrics(gap_book["nav"], ds), "missed": gap_book["missed"]}
    for label, (assets, setup) in cases.items():
        b = play(assets, pool, ds, setup)
        results[label] = metrics(b["nav"], ds)
    return results


def timing(s: Sample, p: Policy) -> dict:
    ds = s.dates
    phases = []
    starts = {}
    for i in range(MONTH):
        b = play(*prepare(s, p, i), ds)
        phases.append(metrics(b["nav"], ds))
    for year in range(FIRST_START, LAST_START + 1):
        days = [d for d in ds if d[:4] >= str(year)]
        part = replace(s, dates=days)
        starts[str(year)] = metrics(play(*prepare(part, p), days)["nav"], days)
    return {"phases": phases, "starts": starts}


def strip(a: Assets, p: Pool, ds: list[str], excluded: list[dict]) -> dict:
    assets = a.copy()
    for x in excluded:
        c = x["code"]
        model = assets[c]
        k = p[c]
        events = {d: y for d, y in model.events[k].items() if y != BUY or not x["signal"] <= d <= (x["exit"] or ds[-1])}
        assets[c] = replace(model, events={**model.events, k: events})
    b = play(assets, p, ds)
    for x in excluded:
        if any(x["signal"] <= d <= (x["exit"] or ds[-1]) and x["code"] in u["units"] for d, u in zip(ds, b["ledger"])):
            raise ArithmeticError("剔除后仍在持有")
    return {**metrics(b["nav"], ds), "removed": [(x["code"], x["entry"]) for x in excluded]}


def dependence(a: Assets, p: Pool, ds: list[str], periods: list[dict]) -> dict:
    """剔除实际入场，保留原始信号在其他资产中的确认功能。"""
    result = {}
    top = sorted([x for x in periods if x["profit"] > 0], key=lambda x: -x["profit"])
    for k, codes in (("gold", {GOLD}), ("equity", set(TRIO)), ("any", set(a))):
        rows = [x for x in top if x["code"] in codes]
        result[k] = [strip(a, p, ds, rows[:n]) for n in DROP if len(rows) >= n]
    return result


def paired_blocks(a: list[float], b: list[float]) -> dict:
    """联合抽取同一交易日的对数差，年化百分点。起点为初始现金。"""
    if len(a) != len(b) or len(a) <= max(BLOCKS):
        raise ValueError("配对日期不足")
    path = [log(x / y) for x, y in zip(a, b)]
    delta = [v - u for u, v in zip(path, path[1:])]
    n = len(delta)
    results = {}
    for length in BLOCKS:
        rng = Random(SEED)
        full, rem = divmod(n, length)
        seq = delta * 2
        sums = [sum(seq[i : i + length]) for i in range(n)]
        pool = []
        for _ in range(DRAWS):
            j = rng.randrange(n)
            total = sum(sums[rng.randrange(n)] for _ in range(full)) + sum(seq[j : j + rem])
            pool.append(total * SESSIONS * 100 / n)
        pool.sort()
        tail = int(DRAWS * TAIL)
        results[str(length)] = [round(pool[tail], 3), round(pool[-tail - 1], 3)]
    return results


def neighbors(s: Sample, p: Policy) -> dict:
    """只改变一个维度，事后检验边界敏感性，不参与排名。"""
    result = {}
    for k, plan in MENU.items():
        if sum(x != y for x, y in zip((p.single, p.gold, p.defense), (plan.single, plan.gold, plan.defense))) == 1:
            b = play(*prepare(s, plan), s.dates)
            result[k] = metrics(b["nav"], s.dates)
    return result
