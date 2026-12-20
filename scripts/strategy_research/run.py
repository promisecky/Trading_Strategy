"""离线研究入口。先验证快照，再对照基线，不写业务数据库。"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from signals import (
    ALL_TREND,
    CODES,
    CONSTANTS,
    CORRECTED,
    DAILY,
    FIXED_HALF,
    GENERAL,
    HOLD,
    HYBRID,
    LEGACY,
    SIZED,
    SIZED_TARGETS,
    SOFT,
    STRATEGIES,
    VOL_TARGETS,
    Signals,
)
from study import experiment, omit_one, paired
from verify import challenge_book, verify_prefixes

from portfolio.analysis.research.ledger import Terms
from portfolio.analysis.research.trend import ENTRY_GATE, EXIT_GATE, RECLAIM

START = "2025-04-01"
END = "2026-12-15"
EARLY = "2022-10-10"
BEFORE = "2025-03-31"
CORE_START = "2023-01-03"
CORE = ("510300", "512100", "588200")  # 前轮研究预先选定的三条信号
LATE_LISTING = "563300"  # 2023-09 才上市，两个时期的对照均排除
MATURE = tuple(c for c in GENERAL if c != LATE_LISTING)
EXPENSIVE = Terms(fee=Decimal("0.002"))
DELAYED = Terms(delay=2)
JOINT = Terms(delay=DELAYED.delay, fee=EXPENSIVE.fee)
BASE = Terms()
BOUNDARIES = (0.0, 100.0)  # 用两个极端申赎概率重放不完整窗口


def execute(data: dict) -> dict:
    s = Signals(data)
    lagged = Signals(data, lag=1)
    cases = {k: experiment(data, s, k, CODES, START, END, BASE) for k in STRATEGIES}
    stresses = (("delayed", s, DELAYED), ("fees", s, EXPENSIVE), ("lag", lagged, BASE), ("joint", lagged, JOINT))
    for k in (CORRECTED, HYBRID, DAILY, SOFT, "vol20", *SIZED_TARGETS, "fixed75"):
        for label, source, t in stresses:
            cases[k + "_" + label] = experiment(data, source, k, CODES, START, END, t)
    for k in (ALL_TREND, DAILY, HOLD, FIXED_HALF, SOFT, ENTRY_GATE, EXIT_GATE, RECLAIM, "fixed75", *VOL_TARGETS):
        for label, start, end in (("early", EARLY, BEFORE), ("late", START, END), ("joined", EARLY, END)):
            cases[k + "_" + label] = experiment(data, s, k, MATURE, start, end, BASE)
    for value in BOUNDARIES:
        cases[f"bound_{int(value)}"] = experiment(data, Signals(data, bound=value), CORRECTED, CODES, START, END, BASE)
    for k in (CORRECTED, *SIZED_TARGETS, *CONSTANTS, HOLD):
        cases[k + "_core"] = experiment(data, s, k, CORE, CORE_START, END, BASE)
        if k != HOLD:
            cases[k + "_core_lag"] = experiment(data, lagged, k, CORE, CORE_START, END, BASE)
    for k, m in cases.items():
        print(k, *(m[field] for field in ("total", "cagr", "mdd", "sharpe", "avg_invested", "buys")))
    ci = {k: paired(cases[HYBRID]["nav"], cases[k]["nav"]) for k in (LEGACY, CORRECTED, DAILY, HOLD)}
    for key, ref in [
        ("vol20_joined", "daily_joined"),
        ("vol20_joined", "all_trend_joined"),
        ("vol20_joined", "fixed75_joined"),
        (SIZED, DAILY),
        (SIZED, "fixed75"),
        (SIZED, "warm"),
        ("vol20", HYBRID),
    ]:
        ci[f"{key}-{ref}"] = paired(cases[key]["nav"], cases[ref]["nav"])
    impact = {k: omit_one(cases[HYBRID], cases[k]) for k in (CORRECTED, DAILY)}
    impact["sized-fixed75"] = omit_one(cases[SIZED], cases["fixed75"])
    print("95% log spread", ci)
    print("omit one", impact)
    checks = verify_prefixes(data, s, START, END)
    faults = challenge_book(s, data, cases[SIZED], BASE)
    return {
        "experiments": cases,
        "paired_ci": ci,
        "omit_one": impact,
        "prefixes": checks,
        "ranks": s.rank_checks,
        "detected_faults": faults,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    payload = args.snapshot.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != args.sha256 or args.snapshot.resolve() == args.output.resolve():
        raise ValueError("输入文件摘要不符或输出覆盖快照")
    data = json.loads(gzip.decompress(payload))
    report = execute(data)
    report["sha256"] = digest
    args.output.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    main()
