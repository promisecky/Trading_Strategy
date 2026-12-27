"""锁定 s10_plus_b30。中证1000在 2024 年 1 月的未确认买入仍曾大跌，
仅在科创完成预热后降低其单独入场预算。红利走反弹通道。黄金与国债的检查锚点
固定在 2017-02-06，改变图表区间或刷新页面不会改变交易日。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from base.analysis.strategy.kc50 import run_kc50_strategy
from base.analysis.strategy.router import _inject_percentile
from base.analysis.strategy.zz import run_zz_strategy
from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.execution import Assets, Pool, simulate
from portfolio.analysis.focus.continuous.launch import ready
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.history import BOND, GOLD, RULE
from portfolio.analysis.focus.domestic.mandate import Policy, assemble, scale
from portfolio.analysis.focus.profiles import NATIVE, QUARTER, REBOUND, Asset, build_asset, feature
from portfolio.analysis.focus.refine import INCOME, SMALL, TECH, adjust
from portfolio.analysis.focus.structure import DYNAMIC
from portfolio.analysis.research.observations import signal_rows
from portfolio.analysis.research.prices import continuous

PLAN = Policy(10, "plus", "b30")
CORE = {SMALL: NATIVE, INCOME: REBOUND, TECH: NATIVE}
NAMES = {SMALL: "中证1000", TECH: "科创50", INCOME: "中证红利", GOLD: "华安黄金", BOND: "5年国债"}
TERMS = Setup(slots=len(NAMES), initial=1_000_000, fee=Decimal("0.0005"))
MAX_TICKET = 1_000_000  # 基金竞价交易单笔上限
SESSIONS = 3
FIRST = "2017-02-06"
FROZEN = "2026-12-15"
LAG = 1


@dataclass(frozen=True)
class Replay:
    assets: Assets
    pool: Pool
    book: dict
    reasons: dict[tuple[str, str], str]
    raw_tech: dict[str, str]
    calendar: list[str]  # 策略全局时钟，跟投截取资金账时不重置确认窗口和检查日
    tech_start: str
    evidence: dict[tuple[str, str], dict]
    initial: int = TERMS.initial
    observations: dict | None = None


def _build_equities(packet: dict) -> tuple[Assets, dict, dict]:
    calendar = packet["market"]
    index = {x["date"]: x for x in calendar}
    tp = {d: {"percentile": v["tp"]} for d, v in index.items()}
    mp = {d: {"percentile": v["mp"]} for d, v in zip(list(index)[LAG:], calendar)}
    assets = {}
    reasons = {}
    evidence = {}
    observations = {}
    for c in CORE:
        bars = packet["bars"][c]
        rows = signal_rows(c, bars, index, LAG, None)
        annotated = _inject_percentile(rows, tp, mp)
        if c in (SMALL, TECH):
            observations[c] = annotated
        trades = None
        if c == SMALL:
            trades = run_zz_strategy(annotated, trade_start=FIRST)["trades"]
        elif c == TECH:
            trades = run_kc50_strategy(annotated)["trades"]
            start = ready(rows)
            if not start or any(t["date"] < start for t in trades):
                raise ValueError("科创预热条件不完整")
        by_day = {row["date"]: row for row in annotated}
        for t in trades or []:
            row = by_day[t["date"]]
            evidence[c, t["date"]] = {
                k: row.get(k) for k in ("price_position", "share_prob", "volume_ratio", "shares_delta_yi")
            }
            reasons[c, t["date"]] = t["reason"]
        assets[c] = build_asset(c, bars, rows, trades)
    if min(assets[SMALL].features) != FIRST:
        raise ValueError("小盘预热日不符")
    return (
        assets,
        reasons,
        {"start": start, "raw": assets[TECH].events[NATIVE], "evidence": evidence, "inputs": observations},
    )


def _funds(packet: dict) -> Assets:
    result = {}
    for c in (GOLD, BOND):
        bars = packet["bars"][c]
        series = continuous(bars)
        changes = [y["close"] / x["close"] - 1 for x, y in zip(series, series[1:])]
        fs = {b["date"]: feature(series, changes, i) for i, b in enumerate(series) if i >= QUARTER}
        result[c] = Asset(c, {b["date"]: b for b in bars}, fs, {RULE: {}})
    return result


def _capacity(assets: Assets) -> Assets:
    """回测、跟投和计划统一按盘口容量和单笔申报上限中的较小者排单。"""
    result = {}
    for c, a in assets.items():
        features = {d: replace(f, capacity=MAX_TICKET) if f.capacity > MAX_TICKET else f for d, f in a.features.items()}
        result[c] = replace(a, features=features)
    return result


def replay(packet: dict) -> Replay:
    dates = [r["date"] for r in packet["market"] if r["date"] >= FIRST]
    core, reasons, tech = _build_equities(packet)
    dynamic = scale(adjust(core, dates, DYNAMIC), dates, tech["start"], tech["raw"], PLAN.single)
    assets, pool = assemble(dynamic, CORE, _funds(packet), dates, PLAN)
    assets = _capacity(assets)
    book = simulate(assets, dates, pool, TERMS, SESSIONS, economical=True)
    verify(book, assets, pool, TERMS, SESSIONS, economical=True)
    return Replay(
        assets, pool, book, reasons, tech["raw"], dates, tech["start"], tech["evidence"], observations=tech["inputs"]
    )
