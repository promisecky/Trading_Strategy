"""账户首尾与现金重启分开。2021 年全年从 2020 年末收盘计量，子区间默认锚定指定日收盘。"""

from __future__ import annotations

from itertools import groupby
from statistics import fmean

from focus import TRIO, evaluate
from launch_inputs import TERMS, History
from study import metrics
from universe import overview

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.attribution import attribute, cycles
from portfolio.analysis.focus.continuous.execution import Assets, simulate
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.refine import BUY, TECH

EARLY = "2020"
AFTER = "2022"  # 只分段报告，信号与执行不依赖自然年
ANCHORS = ("2020-11-16", "2021-12-22", "2022-01-04", "2025-01-02")


def interval(book: dict, start_date: str, end_date: str = "", *, calendar: bool = False) -> dict:
    dates = book["dates"]
    first = next(i for i, d in enumerate(dates) if d >= start_date)
    end = next((i for i, d in enumerate(dates) if end_date and d > end_date), len(dates))
    anchor = first - 1 if calendar and first else first
    nav = book["nav"][anchor:end]
    stats = metrics([x / nav[0] for x in nav], dates[anchor:end])
    ledger = book["ledger"][first:end]
    return {
        **stats,
        "anchor": dates[anchor],
        "end": dates[end - 1],
        "days": len(ledger),
        "avg_use": round(100 * fmean(r["exposure"] for r in ledger), 3),
        "cash_days": sum(not r["units"] for r in ledger),
        "hold_days": {c: sum(c in r["units"] for r in ledger) for c in TRIO},
    }


def summary(book: dict) -> dict:
    return {
        "full": overview(book),
        "early": interval(book, EARLY, "2021-12-31", calendar=True),
        "later": interval(book, AFTER, calendar=True),
    }


def snapshot(book: dict, assets: Assets, setup: Setup) -> dict:
    daily = attribute(book, assets, setup.initial)
    rounds = cycles(book, assets, daily)
    annual = {}
    for year in sorted({d[:4] for d in book["dates"]}):
        row = interval(book, year, year + "-12-31", calendar=True)
        rows = [x for x in daily if x["date"].startswith(year)]
        row["pnl"] = {c: round(sum(x["pnl"][c] for x in rows), 2) for c in TRIO}
        annual[year] = row
    return {**summary(book), "annual": annual, "cycles": rounds, "book": book}


def run(assets: Assets, dates: list[str], sessions: int, setup: Setup = TERMS) -> dict:
    book = simulate(assets, dates, TRIO, setup, sessions)
    verify(book, assets, TRIO, setup, sessions)
    return book


def original(h: History, dates: list[str]) -> dict:
    return evaluate(h.assets, dates, {d[:4]: TRIO for d in dates}, TERMS)["book"]


def anchors(h: History, book: dict) -> dict:
    comparisons = {}
    for start in ANCHORS:
        i = h.dates.index(start)
        reboot = original(h, h.dates[i:])
        comparisons[start] = {
            "continuous": interval(book, start),
            "holdings": book["ledger"][i]["units"],
            "cash": overview(reboot),
            "cash_2021": interval(reboot, "2021", "2021-12-31", calendar=True) if start < "2021" else None,
        }
    return comparisons


def post_events(book: dict) -> list[tuple]:
    """同一原始订单分笔只计一次，保留首次实际成交日。"""
    result: dict = {}
    for t in book["trades"]:
        if t["date"] >= AFTER:
            result.setdefault((t["signal"], t["code"], t["action"]), t["date"])
    return sorted(result.items())


def compare_early(h: History, case: dict, reference: dict) -> dict:
    events = [t for t in case["trades"] if t["code"] == TECH and t["date"] < AFTER]
    last = h.dates.index(next(d for d in h.dates if d >= AFTER)) - 1
    return {
        **summary(case),
        "trades": events,
        "year_end": case["ledger"][last]["units"],
        "annual_2021": interval(case, "2021", "2021-12-31", calendar=True),
        "same_later": post_events(case) == post_events(reference),
    }


def spells(book: dict) -> list[dict]:
    """按实际收盘持仓识别连续空仓区间，不能从信号时间反推成交。"""
    early = [d for d, row in zip(book["dates"], book["ledger"]) if EARLY <= d < AFTER and not row["units"]]
    pos = {d: i for i, d in enumerate(book["dates"])}
    runs = []
    for _, items in groupby(enumerate(early), key=lambda item: pos[item[1]] - item[0]):
        dates = [d for _, d in items]
        runs.append({"start": dates[0], "end": dates[-1], "days": len(dates)})
    return runs


def status(h: History, book: dict) -> dict:
    result = {}
    for c, rule in TRIO.items():
        a = h.assets[c]
        fills = [t for t in book["trades"] if t["code"] == c and t["action"] == BUY]
        result[c] = {
            "listing": min(a.bars),
            "risk_ready": min(a.features),
            "ready": h.starts[c],
            "signal": min(d for d, v in a.events[rule].items() if v == BUY),
            "buy": fills[0]["date"],
        }
    return result
