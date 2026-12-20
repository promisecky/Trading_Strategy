"""固定三只的专项复核。2025 年起检验，2022 年以来含选样，只作历史解释。"""

from __future__ import annotations

import argparse
from copy import deepcopy
from decimal import Decimal
from math import ceil
from pathlib import Path

from champion import load_snapshot, save
from focus import START_LONG, START_TEST, TRIO, compare, evaluate
from selection import COMMON, truncate
from study import paired
from universe import DIGEST, LAST, SPECIAL, prepare

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.profiles import FAST, HOLD, NATIVE, PROFILE, Asset
from portfolio.analysis.research.prices import continuous
from portfolio.analysis.research.rounds import audit_rounds

BUDGET = "0.6"  # 训练期选定的三槽位总入场预算
SETUP = Setup(capital_fraction=Decimal(BUDGET))
SLIPPAGE = Setup(capital_fraction=Decimal(BUDGET), fee=Decimal("0.002"))
LATE = Setup(capital_fraction=Decimal(BUDGET), lag=2)
CUTOFF = "2025-12-31"


def rounds(assets: dict[str, Asset], book: dict) -> list[dict]:
    """逐轮核算交易净损益，除息权利归属于前一日持有人。十日回撤独立于实际卖出日。"""
    details = []
    for c in TRIO:
        fills = [t for t in book["trades"] if t["code"] == c]
        seq = continuous(list(assets[c].bars.values()))
        dates = [b["date"] for b in seq if book["dates"][0] <= b["date"] <= book["dates"][-1]]
        # 只借用标的十日回撤和持仓波段标记。组合每轮资金口径由实际现金流单独计算。
        paths = audit_rounds(seq, dates, fills, [1.0] * len(dates))
        for i, path in enumerate(paths):
            buy = fills[2 * i]
            sell = fills[2 * i + 1] if 2 * i + 1 < len(fills) else None
            cost = buy["price"] * buy["quantity"] + buy["fee"]
            last = sell["date"] if sell else dates[-1]
            cash = 0.0
            units = buy["quantity"]
            for d in dates:
                if buy["date"] < d <= last:
                    b = assets[c].bars[d]
                    if "split" in b:
                        units = ceil(units * b["split"] - 1e-9)
                    cash += units * b.get("dps", 0)
            proceeds = (sell["price"] * units - sell["fee"]) if sell else assets[c].bars[last]["close"] * units
            gain = proceeds + cash - cost
            details.append(
                {
                    "code": c,
                    "name": PROFILE[c][0],
                    "entry": buy["date"],
                    "signal": buy["signal"],
                    "exit": path["exit"],
                    "open": buy["price"],
                    "quantity": buy["quantity"],
                    "sell": sell["price"] if sell else None,
                    "dividends": cash,
                    "profit": round(gain, 4),
                    "return_pct": round(100 * gain / cost, 3),
                    "mdd10": path["underlying_mdd_10_pct"],
                    "waves": path["waves"],
                }
            )
    if abs(sum(x["profit"] for x in details) - book["ledger"][-1]["value"] + SETUP.initial) > 0.01:
        raise ArithmeticError("逐轮损益与总账户不一致")
    return sorted(details, key=lambda x: x["entry"])


def restrict(assets: dict[str, Asset], dates: list[str], pool: dict, setup: Setup = SETUP) -> dict:
    result = evaluate(assets, dates, {d[:4]: pool for d in dates}, setup)
    result.pop("book")
    return result


def check(assets: dict[str, Asset], calendar: list[str], start: str) -> dict:
    dates = [d for d in calendar if d >= start]
    pool = {d[:4]: TRIO for d in dates}
    core = compare(assets, dates, pool, BUDGET, True)
    book = core["base"]["book"]
    core["rounds"] = rounds(assets, book)
    core["omit"] = {c: restrict(assets, dates, {k: m for k, m in TRIO.items() if k != c}) for c in TRIO}
    core["fees"] = restrict(assets, dates, TRIO, SLIPPAGE)
    core["late"] = restrict(assets, dates, TRIO, LATE)
    hold = evaluate(assets, dates, {y: dict.fromkeys(TRIO, HOLD) for y in pool}, SETUP)
    core["log_spread"] = paired(book["nav"], hold.pop("book")["nav"])
    core["hold"] = hold
    core["light_hold"] = restrict(assets, dates, dict.fromkeys(TRIO, HOLD), Setup(capital_fraction=Decimal("0.2")))
    native = {year: dict.fromkeys(TRIO, NATIVE) for year in pool}
    core["all_native"] = evaluate(assets, dates, native, SETUP)
    core["native_rounds"] = rounds(assets, core["all_native"]["book"])
    # 仅作平均仓位接近的事后对照，不能用于反向调整入选参数。
    core["light_native"] = restrict(assets, dates, dict.fromkeys(TRIO, NATIVE), Setup(capital_fraction=Decimal("0.4")))
    core["all_break20"] = restrict(assets, dates, dict.fromkeys(TRIO, FAST))
    copy = deepcopy({c: assets[c] for c in TRIO})
    winners = sorted((x for x in core["rounds"] if x["exit"] and x["profit"] > 0), key=lambda r: -r["profit"])
    for i, row in enumerate(winners[:3], 1):
        c = row["code"]
        del copy[c].events[TRIO[c]][row["signal"]]
        core[f"drop_{i}"] = restrict(copy, dates, TRIO)
    return core


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--end-date", default=LAST)
    args = parser.parse_args()
    data = load_snapshot(args.snapshot, DIGEST)
    if args.end_date not in {b["date"] for b in data["market"] if b["date"] >= CUTOFF}:
        raise ValueError("复核截止日须为 2025 年末或以后的已覆盖交易日")
    assets, calendar = prepare(truncate(data, args.end_date))
    starts = {"review": START_TEST, "history": SPECIAL, "long": START_LONG, "common": COMMON}
    results = {k: check(assets, calendar, start) for k, start in starts.items()}
    for k, r in results.items():
        print(k, *(r["base"][m] for m in ("cagr", "mdd", "sharpe", "buys")))
    save({"sha256": DIGEST, "pool": TRIO, **results}, args.output, args.snapshot)


if __name__ == "__main__":
    main()
