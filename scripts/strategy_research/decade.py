"""三只 ETF 十年分阶段实验。账本与分析结论均仅供离线研究。"""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from pathlib import Path

from champion import load_snapshot, save
from decade_annual import walk
from decade_checks import WINDOWS, challenge, check_cutoffs, neighbours, perturb
from decade_design import MID, UPPER, Trial, choose, replay
from decade_inputs import DIGEST_V5, history, observations, verify
from focus import TRIO
from selection import truncate
from shortlist import rounds
from study import paired
from universe import TRAIN

from portfolio.analysis.focus.profiles import Asset
from portfolio.analysis.focus.refine import MUTUAL, Design

KEEP = ("original", "entry", "selected", "shadow", "entry30")


def freeze(data: dict) -> tuple[dict, dict[str, Trial]]:
    a, dates, _ = history(truncate(data, TRAIN))
    fit, trials = choose(a, dates)
    # 解释性消融。影子版本保留原退出、对近一周双买点增加预算，不回写筛选结果。
    entry = trials["entry"][0]
    trials.update(
        original30=(Design(), UPPER),
        entry25=(entry, MID),
        entry30=(entry, UPPER),
        shadow=(replace(entry, budget=MUTUAL), UPPER),
    )
    return fit, trials


def evaluate_window(assets: dict[str, Asset], dates: list[str], trials: dict[str, Trial], start_date: str) -> dict:
    chosen = [d for d in dates if d >= start_date]
    results = {}
    for name, t in trials.items():
        record = replay(assets, dates, t, start_date, name in KEEP)
        if name in KEEP:
            record["rounds"] = rounds(assets, record["base"]["book"])
        results[name] = record
    spreads = {}
    for left, right in (("entry", "original"), ("shadow", "original"), ("shadow", "entry30"), ("shadow", "selected")):
        spreads[f"{left}-{right}"] = paired(results[left]["base"]["book"]["nav"], results[right]["base"]["book"]["nav"])
    return {
        "start": chosen[0],
        "end": chosen[-1],
        "days": len(chosen),
        "portfolios": results,
        "paired": spreads,
        "stress_tests": challenge(assets, chosen, trials["shadow"], results["shadow"]),
    }


def experiment(data: dict) -> dict:
    coverage = verify(data)
    fit, trials = freeze(data)
    print(fit["choices"], flush=True)
    assets, dates, records = history(data)
    windows = {k: evaluate_window(assets, dates, trials, start) for k, start in WINDOWS.items()}
    checks = check_cutoffs(data, windows["decade"]["portfolios"], trials, assets)
    return {
        "digest": DIGEST_V5,
        "pool": TRIO,
        "coverage": coverage,
        "raw_signals": records,
        "observations": observations(data),
        "training": fit,
        "trials": {k: {**asdict(spec), "fraction": f} for k, (spec, f) in trials.items()},
        "windows": windows,
        "neighbours": neighbours(assets, dates),
        "walk": walk(data, assets, dates),
        "cutoff_checks": checks,
        "inputs": perturb(data, trials),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = experiment(load_snapshot(args.snapshot, DIGEST_V5))
    for key, block in result["windows"].items():
        for name in KEEP:
            p = block["portfolios"][name]
            print(key, name, *(p["base"][k] for k in ("total", "cagr", "mdd", "avg_use", "buys")), p["stress"]["cagr"])
    save(result, args.output, args.snapshot)


if __name__ == "__main__":
    main()
