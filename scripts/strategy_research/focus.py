"""17 只 ETF 的逐只策略实验、年度冻结和最多三只的现金组合。"""

from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path

from champion import load_snapshot, save
from selection import COMMON, SEASONED, period, rating, truncate
from study import paired
from universe import DIGEST, LAST, PLANS, TRAIN, individual, overview, prepare, rolling

from portfolio.analysis.focus.audit import audit
from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.engine import Plan, run_book
from portfolio.analysis.focus.profiles import Asset

FRACTIONS = ("0.6", "1")
START_TEST = "2025-01-02"
START_LONG = "2023-01-03"
PAIR = {"512100": "native", "515080": "rebound"}  # 2022–2024 年仅这两只正分
TRIO = {**PAIR, "588000": "native"}  # 第三名负分，单独检验加一只带来的影响


def evaluate(assets: dict[str, Asset], dates: list[str], plan: Plan, setup: Setup) -> dict:
    book = run_book(assets, dates, plan, setup)
    checked = audit(book, assets, plan, setup)
    annual = {year: period(book, year) for year in sorted({d[:4] for d in dates})}
    return {**overview(book), "verified": checked, "annual": annual, "book": book}


def compare(assets: dict[str, Asset], dates: list[str], plan: Plan, fraction: str, keep: bool) -> dict:
    settings = Setup(capital_fraction=Decimal(fraction))
    pressure = Setup(capital_fraction=Decimal(fraction), lag=2, fee=Decimal("0.002"))
    normal = evaluate(assets, dates, plan, settings)
    stress = evaluate(assets, dates, plan, pressure)
    stress.pop("book")
    if not keep:
        normal.pop("book")
    return {"base": normal, "stress": stress, **rating(normal, stress)}


def select(data: dict) -> tuple[dict, str, str]:
    assets, dates = prepare(truncate(data, TRAIN))
    plans, _ = rolling(assets, dates)
    results = {}
    for f in FRACTIONS:
        for name in PLANS:
            results[name + "/" + f] = compare(assets, dates, plans[name], f, False)
    passed = [n for n, record in results.items() if record["eligible"]]
    if not passed:
        raise ValueError("无合格限持配置")
    winner = max(passed, key=lambda k: results[k]["score"])
    name, fraction = winner.split("/")
    return results, name, fraction


def _same_history(assets: dict[str, Asset], dates: list[str], plans: dict[str, Plan], old: dict) -> None:
    for key, result in old.items():
        name, fraction = key.split("/")
        test = compare(assets, [d for d in dates if d <= TRAIN], plans[name], fraction, False)
        if test != result:
            raise ArithmeticError(f"{key} 未来数据改变历史结果")


def _validate(data: dict, name: str, fraction: str, training: dict) -> dict:
    assets, dates = prepare(data)
    plans, history = rolling(assets, dates)
    _same_history(assets, dates, plans, training)
    if plans["top3"]["2025"] != PAIR:
        raise ValueError("两只核心的年度选择无法复现")
    full = {k: compare(assets, dates, p, fraction, True) for k, p in plans.items()}
    test_dates = [d for d in dates if d >= START_TEST]
    comparisons = dict(plans)
    comparisons.update({key: {"2025": pool, "2026": pool} for key, pool in [("pair", PAIR), ("trio", TRIO)]})
    test = {k: compare(assets, test_dates, p, fraction, True) for k, p in comparisons.items()}
    matching = {}
    for start in (START_LONG, COMMON):
        aligned = {
            y: {c: r for c, r in pool.items() if start == COMMON or c in SEASONED} for y, pool in plans[name].items()
        }
        matching[start] = compare(assets, [d for d in dates if d >= start], aligned, fraction, True)
    intervals = {
        k: paired(test[name]["base"]["book"]["nav"], t["base"]["book"]["nav"]) for k, t in test.items() if k != name
    }
    return {
        "plans": plans,
        "history": history,
        "full": full,
        "test": test,
        "matching": matching,
        "intervals": intervals,
        "individual": individual(assets, dates),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = load_snapshot(args.snapshot, DIGEST)
    if data["market"][-1]["date"] != LAST:
        raise ValueError("截止日期错误")
    training, name, fraction = select(data)
    print("selected", name, fraction, flush=True)
    result = _validate(data, name, fraction, training)
    for window in ("full", "test", "matching"):
        for k, item in result[window].items():
            base = item["base"]
            print(
                window,
                k,
                *(base[f] for f in ("total", "cagr", "mdd", "sharpe", "avg_use", "buys")),
                item["stress"]["cagr"],
                item["stress"]["mdd"],
            )
    save(
        {"sha256": DIGEST, "selected": name, "fraction": fraction, "training": training, **result},
        args.output,
        args.snapshot,
    )


if __name__ == "__main__":
    main()
