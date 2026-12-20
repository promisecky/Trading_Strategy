"""仅使用人民币场内基金。python scripts/strategy_research/domestic.py 快照目录 输出.json。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from champion import load_snapshot, save
from decade_inputs import DIGEST_V5, verify
from domestic_checks import CHECK, cutoffs, omit_peak, phases, pressure, starts
from domestic_diagnostics import audit_result, risk
from domestic_explore import explore
from domestic_plans import Tape, plans, run
from launch_inputs import independent

from portfolio.analysis.focus.domestic.history import prepare_funds

DIGEST = "3e59c1de9c46723d87f64bdff269ab7f17ca8fe040be2123b60ea5bf6b9c285b"


def study(data: dict, source: dict) -> dict:
    verify(data)
    h = independent(data)
    assets = prepare_funds(source, h.dates)
    tape = Tape(h.assets, assets, source, h.dates)
    pool = plans()
    cases = {}
    base = run(tape, pool["base"])[0]
    for name, p in pool.items():
        b, a, e = run(tape, p)
        row = audit_result(b, a, source, base, e)
        if name not in CHECK:
            row.pop("book")
        cases[name] = row
        print(name, row["full"]["cagr"], row["full"]["mdd"], flush=True)
    results = {
        "inputs": [DIGEST_V5, DIGEST],
        "cases": cases,
        "supplement": explore(tape, pool, cases),
        "risk": risk({**assets, **h.assets}, h.dates, base),
        "omit": omit_peak(cases),
        "prefix": cutoffs(data, source, pool, cases),
    }
    print("prefix", results["prefix"], flush=True)
    results.update(pressure=pressure(tape, pool), phases=phases(tape, pool), starts=starts(tape, pool))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    price = args.folder / "decade-v5.json.gz"
    funds = args.folder / "domestic-v9.json.gz"
    if args.output.resolve() == funds.resolve() or (args.output.exists() and args.output.samefile(funds)):
        raise ValueError("禁止覆盖跨资产快照")
    results = study(load_snapshot(price, DIGEST_V5), load_snapshot(funds, DIGEST))
    save(results, args.output, price)


if __name__ == "__main__":
    main()
