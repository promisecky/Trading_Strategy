"""三只组合时效性与闲置资金研究。按经济日等待、分笔限量、现金增量分别复核。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from champion import load_snapshot, save
from decade_inputs import DIGEST_V5, verify
from launch_inputs import TERMS, independent
from launch_metrics import run, snapshot, summary
from resilience_cash import DIGEST_CASH, cash_cases
from resilience_checks import challenge
from resilience_roll import rolling
from resilience_timing import PRESSURE, STAGED, alternatives, cases, disturbed, execution, unavailable
from study import paired

from portfolio.analysis.focus.refine import SMALL, TECH


def study(data: dict, source: dict) -> dict:
    coverage = verify(data)
    h = independent(data)
    assets, origins = cases(data, h)
    rows = {}
    pressure = {}
    for k, a in assets.items():
        b = run(a, h.dates, STAGED)
        rows[k] = snapshot(b, a, TERMS)
        pressure[k] = summary(run(a, h.dates, STAGED, PRESSURE))
    absent = disturbed(data, "absent", (SMALL, TECH))
    cash = cash_cases({k: row["book"] for k, row in rows.items() if k not in ("small", "tech")}, source)
    roll = rolling(assets, rows, source)
    checks = challenge(data, source, assets, rows, cash, roll)
    return {
        "inputs": [DIGEST_V5, DIGEST_CASH],
        "coverage": coverage,
        "checks": checks,
        "timing": rows,
        "origins": origins,
        "execution": execution(h),
        "partial": alternatives(h),
        "pressure": pressure,
        "intervals": {k: paired(rows["wait_1"]["book"]["nav"], rows[k]["book"]["nav"]) for k in ("base", "both")},
        "missing": {"original": summary(run(absent.assets, h.dates, STAGED)), **unavailable(absent)},
        "cash": cash,
        "roll": roll,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    price = args.folder / "decade-v5.json.gz"
    rate = args.folder / "repo-v8.json.gz"
    if args.output.resolve() == rate.resolve() or (args.output.exists() and args.output.samefile(rate)):
        raise ValueError("禁止覆盖利率快照")
    result = study(load_snapshot(price, DIGEST_V5), load_snapshot(rate, DIGEST_CASH))
    save(result, args.output, price)
    print(result["checks"])
    for k, case in result["timing"].items():
        print(k, case["full"]["cagr"], case["later"]["cagr"])


if __name__ == "__main__":
    main()
