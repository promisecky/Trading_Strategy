"""境内 ETF 第十轮。先截断并锁定候选，再重建连续账户，最后独立复核。"""

from __future__ import annotations

import argparse
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from champion import load_snapshot, save
from decade_inputs import DIGEST_V5, verify
from domestic import DIGEST
from domestic_diagnostics import audit_result
from domestic_plans import Plan, Tape, plans, run
from final_checks import dependence, neighbors, paired_blocks, perturbations, prefix_checks, pressure, timing
from final_evidence import decisions
from final_plans import CUTOFF, MENU, PRIOR, Sample, play, prepare, sample, select
from launch_metrics import interval

from portfolio.analysis.focus.domestic.account_risk import measures, rounds_by_asset
from portfolio.analysis.focus.domestic.mandate import Policy

AFTER = "2025-01-01"


def analyze(s: Sample, plan: Policy, data: dict, source: dict, core: dict, other: dict, details: bool) -> dict:
    a, p = prepare(s, plan)
    b = play(a, p, s.dates)
    row = audit_result(b, a, source, core, {})
    row.update(
        plan=asdict(plan),
        holdout=interval(b, AFTER, calendar=True),
        train=interval(b, s.dates[0], CUTOFF),
        risk=measures(b, a, row["full"]),
        funds=rounds_by_asset(b, a, row["cycles"]),
        drop=dependence(a, p, s.dates, row["cycles"]),
        pressure=pressure(s, plan, other),
        **timing(s, plan),
    )
    if details:
        row.update(decisions(s, plan, a, p, b, data))
    return row


def study(data: dict, source: dict) -> dict:
    selection = select(sample(data, source, CUTOFF))
    plan = MENU[selection["winner"]]
    print("locked", plan.name, flush=True)
    coverage = verify(data)
    s = sample(data, source)
    tape = Tape(s.h.assets, s.adds, source, s.dates)
    core, assets, _ = run(tape, Plan())
    base = audit_result(core, assets, source, core, {})
    base["holdout"] = interval(core, AFTER, calendar=True)
    other = perturbations(s, data, source)
    old = analyze(s, PRIOR, data, source, core, other, False)
    if old["book"] != run(tape, plans()["pair_bond_200"])[0]:
        raise ArithmeticError("上轮已冻结对照有变动")
    winner = analyze(s, plan, data, source, core, other, True)
    current = winner["book"]
    print("replay", winner["full"], flush=True)
    cuts = prefix_checks(data, source, plan, current, old["book"])
    return {
        "inputs": [DIGEST_V5, DIGEST],
        "coverage": coverage,
        "selection": selection,
        "starts": s.h.starts,
        "winner": winner,
        "prior": old,
        "base": base,
        "cutoffs": cuts,
        "neighbors": neighbors(s, plan),
        "pairs": {k: paired_blocks(current["nav"], v["book"]["nav"]) for k, v in (("base", base), ("prior", old))},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    funds = args.folder / "domestic-v9.json.gz"
    bars = args.folder / "decade-v5.json.gz"
    if args.output.resolve() == funds.resolve() or (args.output.exists() and args.output.samefile(funds)):
        raise ValueError("禁止覆盖基金行情")
    result = study(load_snapshot(bars, DIGEST_V5), load_snapshot(funds, DIGEST))
    save(result, args.output, bars)


if __name__ == "__main__":
    main()
