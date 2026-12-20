"""信息晚到时的连续账户诊断，不将旧份额覆盖为另一经济日的观测。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from decade_checks import modify
from decade_inputs import FIRST_SHARE
from focus import TRIO
from launch_inputs import TERMS, History, independent
from launch_metrics import run, summary

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.arrival import postpone
from portfolio.analysis.focus.continuous.execution import Assets, simulate
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.profiles import LOT, NATIVE, feature
from portfolio.analysis.focus.refine import HIGH, LOW, SMALL, TECH, WEEK
from portfolio.analysis.research.prices import continuous
from portfolio.analysis.research.trend import CHANNEL, DAILY_ONLY, trend_signals

STAGED = 3  # 沿用上一轮最多三日的执行条件
PRESSURE = replace(TERMS, fee=Decimal("0.002"))  # 单边 20 个基点，含摩擦假设
CAPITALS = (100_000, 500_000, TERMS.initial, 2 * TERMS.initial)


def delay_map(dates: list[str], days: int = 1, phase: int | None = None) -> dict[str, int]:
    active = [d for d in dates if d > FIRST_SHARE]
    return {d: days for i, d in enumerate(active) if phase is None or i % WEEK == phase}


def disturbed(data: dict, mode: str, codes: tuple[str, ...]) -> History:
    """只扰动指定标的。红利只用价格，无需改写。"""
    bars = {c: modify(seq, mode) if c in codes else seq for c, seq in data["bars"].items()}
    return independent(dict(data, bars=bars))


def fee_aware(a: Assets, dates: list[str], setup: Setup) -> dict:
    b = simulate(a, dates, TRIO, setup, STAGED, economical=True)
    verify(b, a, TRIO, setup, STAGED, economical=True)
    return b


def _execution(assets: Assets, dates: list[str], setup: Setup) -> dict:
    cases = {
        "one": run(assets, dates, 1, setup),
        "three": run(assets, dates, STAGED, setup),
        "commission": fee_aware(assets, dates, setup),
    }
    return {k: {**summary(b), "fees": round(sum(t["fee"] for t in b["trades"]), 2)} for k, b in cases.items()}


def execution(h: History) -> dict:
    tight = {}
    for c, a in h.assets.items():
        features = {d: replace(f, capacity=f.capacity // (2 * LOT) * LOT) for d, f in a.features.items()}
        tight[c] = replace(a, features=features)
    result = {}
    for amount in CAPITALS:
        result[str(amount)] = {
            k: _execution(a, h.dates, replace(terms, initial=amount))
            for k, a, terms in (("default", h.assets, TERMS), ("half", tight, TERMS), ("cost", h.assets, PRESSURE))
        }
    return result


def unavailable(h: History) -> dict:
    """无份额时，仅用价格独立重建小盘和科创。按普通预算定仓，不引用既有共振开关。"""
    results = {}
    for model in (CHANNEL, DAILY_ONLY):
        assets = h.assets.copy()
        for c in (SMALL, TECH):
            a = h.assets[c]
            bars = continuous(list(a.bars.values()))
            events = trend_signals(bars, mode=model, start_date=min(a.features))
            changes = [b["close"] / p["close"] - 1 for p, b in zip(bars, bars[1:])]
            features = {
                b["date"]: replace(a.features[b["date"]], weight=feature(bars, changes, i).weight * LOW / HIGH)
                for i, b in enumerate(bars)
                if b["date"] in a.features
            }
            assets[c] = replace(a, events={NATIVE: {t["date"]: t["action"] for t in events}}, features=features)
        results[model] = summary(run(assets, h.dates, STAGED))
    return results


def alternatives(h: History) -> dict:
    results = {}
    for phase in range(WEEK):
        a, _ = postpone(h.assets, h.dates, delay_map(h.dates, phase=phase))
        results[f"phase_{phase}"] = summary(run(a, h.dates, STAGED))
    # 每五周测试一周中断，将该周信号集中延至下周首个交易日。
    for phase in range(WEEK):
        late = {
            d: WEEK - i % WEEK
            for i, d in enumerate(d for d in h.dates if d > FIRST_SHARE)
            if (i // WEEK) % WEEK == phase
        }
        a, _ = postpone(h.assets, h.dates, late)
        results[f"outage_{phase}"] = summary(run(a, h.dates, STAGED))
    return results


def cases(data: dict, h: History) -> tuple[dict[str, Assets], dict]:
    main = {"base": h.assets}
    sources = {}
    for n in (1, 2):
        label = f"wait_{n}"
        main[label], sources[label] = postpone(h.assets, h.dates, delay_map(h.dates, n))
    for key, codes in (("small", (SMALL,)), ("tech", (TECH,)), ("both", (SMALL, TECH))):
        main[key] = disturbed(data, "delay", codes).assets
    return main, sources
