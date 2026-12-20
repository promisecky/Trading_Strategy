"""重跑冻结筛选、顺推与反例检验。按 2024、2025 年末截断，排名不依赖随后数据。"""

from __future__ import annotations

import argparse
from pathlib import Path

from champion import SNAPSHOT_SHA, VERSION, WINNER, load_snapshot, save, simulate
from diagnostics import Omitted, drop_rounds, robustness, verify_history, verify_weights
from selection import (
    BASE,
    BEGIN,
    COMMON,
    EARLY_END,
    FINAL_END,
    SCENARIOS,
    SEASONED,
    STRESS,
    TRAIN_END,
    Candidates,
    period,
    rank_candidates,
    rating,
    summary,
)
from signals import CODES, CORRECTED, DAILY, HOLD, HYBRID
from study import experiment
from verify import challenge_book

from portfolio.analysis.research.ledger import Terms

CONTROLS = (CORRECTED, HOLD, DAILY, HYBRID, "daily-20", "daily-25", "daily-35", "weekly-30", "trail-30")
SHOCKS = {"higher_cost": Terms(fee=STRESS.fee), "delayed": Terms(delay=STRESS.delay)}
GROUPS = {"long": (SEASONED, BEGIN), "common": (CODES, COMMON)}
EVIDENCE = ("date", "close", "change_pct", "volume_ratio", "price_position", "trade_direction", "shares_delta_yi")
ORDER_DAY = "2025-06-05"  # 515880 突破日，下一开盘前只应形成待处理指令


def check_as_of(data: dict, main: dict) -> int:
    """在已知下单日截断。逐日权益必须不变，待处理指令只能在下个交易日形成成交。"""
    partial = simulate(data, ORDER_DAY)
    i = main["dates"].index(ORDER_DAY)
    if partial["account"]["nav"] != main["nav"][: i + 1]:
        raise ArithmeticError("未来行情改变了历史净值")
    expected = {}
    for code, account in main["by_code"].items():
        if [t for t in account["fills"] if t["date"] <= ORDER_DAY] != partial["account"]["by_code"][code]["fills"]:
            raise ArithmeticError(f"{code} 截断成交不一致")
        for trade in account["fills"]:
            if trade["date"] == main["dates"][i + 1]:
                expected[code] = (trade["action"], trade["weight"] or None)
    pending = {o["code"]: (o["action"], o["entry_fraction"]) for o in partial["pending"]}
    if not expected or pending != expected or len(pending) != len(partial["pending"]):
        raise ArithmeticError("待处理指令与次日成交不符")
    return len(pending)


def controls(data: dict, source: Candidates, codes: tuple, start_date: str) -> dict:
    reports = {}
    for name in (WINNER, *CONTROLS):
        cases = {
            label: experiment(data, source, name, codes, start_date, FINAL_END, t) for label, t in SCENARIOS.items()
        }
        base = cases["base"]
        reports[name] = {
            "base": base,
            "stress": summary(cases["stress"]),
            "annual": {year: period(base, year) for year in sorted({d[:4] for d in base["dates"]})},
        }
    return reports


def evaluate(data: dict, source: Candidates, same_day: Candidates, omit: Omitted, group: str) -> dict:
    codes, start = GROUPS[group]
    cases = controls(data, source, codes, start)
    main = cases[WINNER]["base"]
    stats = robustness(main, {k: v["base"] for k, v in cases.items() if k != WINNER})
    stats["drop"] = drop_rounds(data, main, omit)
    stats["shocks"] = {
        key: summary(experiment(data, source, WINNER, codes, start, FINAL_END, terms)) for key, terms in SHOCKS.items()
    }
    stats["same_day_data"] = summary(experiment(data, same_day, WINNER, codes, start, FINAL_END, BASE))
    stats["risk_passed"] = rating(main, cases[WINNER]["stress"])["eligible"]
    for name, case in cases.items():
        print(group, name, summary(case["base"]), flush=True)
        if name != WINNER:
            case["base"] = summary(case["base"])
    return {"cases": cases, **stats}


def run(data: dict) -> dict:
    early = rank_candidates(data, EARLY_END)
    training = rank_candidates(data, TRAIN_END)
    if training["winner"] != WINNER:
        raise ArithmeticError("筛选结果与冻结版本不符，请核查输入或规则改动")
    source, same_day, omit = Candidates(data), Candidates(data, lag=0), Omitted(data)
    groups = {k: evaluate(data, source, same_day, omit, k) for k in GROUPS}
    main = groups["common"]["cases"][WINNER]["base"]
    checks = {
        "pending_orders": check_as_of(data, main),
        "weights": verify_weights(data, source),
        "history": verify_history(data, source),
        "faults": challenge_book(source, data, main, BASE, model=WINNER),
        "ranks": source.rank_checks,
    }
    print("checks", checks)
    return {
        "version": VERSION,
        "sha256": SNAPSHOT_SHA,
        "early": early,
        "training": training,
        "groups": groups,
        "forward_2025": training["ranking"][early["winner"]]["annual"]["2025"],
        "checks": checks,
        "events": {
            c: [{k: r[k] for k in EVIDENCE} for r in source.rows[c] if r["trade_direction"] != "NEUTRAL"] for c in CODES
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = run(load_snapshot(args.snapshot, SNAPSHOT_SHA))
    save(report, args.output, args.snapshot)


if __name__ == "__main__":
    main()
