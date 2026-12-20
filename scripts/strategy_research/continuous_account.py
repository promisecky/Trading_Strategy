"""独立预热的三只连续账户。运行 python scripts/strategy_research/continuous_account.py 快照目录 输出.json。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from champion import load_snapshot, save
from decade_inputs import DIGEST_V5, verify
from launch_checks import CENTRAL, MODELS, QUARTER_BREAK, SESSIONS, matched, peers, prefixes, stress
from launch_inputs import TERMS, History, independent
from launch_liquidity import participation, pressure
from launch_metrics import anchors, compare_early, original, post_events, run, snapshot, spells, status, summary
from study import paired
from universe import DIGEST

from portfolio.analysis.focus.refine import INCOME, SMALL, TECH


def alternatives(h: History, reference: dict) -> dict:
    early = {}
    for m in MODELS:
        assets = h.overlay(TECH, m)
        early[m.name] = compare_early(h, run(assets, h.dates, 1), reference)
    checks = {}
    for c in (SMALL, INCOME):
        checks[c] = {m.name: summary(run(h.overlay(c, m), h.dates, 1)) for m in CENTRAL}
    idle: dict = {}
    for c in (SMALL, INCOME):
        idle[c] = {}
        for model in CENTRAL:
            candidate = h.overlay(c, model, idle_only=True)
            idle[c][model.name] = {}
            for n in (1, 3):
                book = run(candidate, h.dates, n)
                idle[c][model.name][str(n)] = {
                    **summary(book),
                    "spells": spells(book),
                    "trades": [t for t in book["trades"] if t["date"].startswith("2020")],
                }
    return {"early": early, "ongoing": checks, "idle_only": idle}


def research(data: dict, other: dict) -> dict:
    coverage = verify(data)
    h = independent(data)
    old = original(h, h.dates)
    books = {str(n): run(h.assets, h.dates, n) for n in SESSIONS}
    one, three = books["1"], books["3"]
    short = h.overlay(TECH, QUARTER_BREAK)
    cases = {k: snapshot(book, h.assets, TERMS) for k, book in {"original": old, **books}.items()}
    cases["joint"] = snapshot(run(short, h.dates, 3), short, TERMS)
    for v in cases.values():
        v["participation"] = participation(v["book"], h.assets)
    return {
        "spells": spells(old),
        "pressure": pressure(h, three),
        "digests": [DIGEST_V5, DIGEST],
        "coverage": coverage,
        "status": status(h, old),
        "cases": cases,
        "anchors": anchors(h, old),
        "prefixes": prefixes(data, h, three),
        "same_later": {k: post_events(row["book"]) == post_events(old) for k, row in cases.items()},
        "paired_log_interval": paired(three["nav"], one["nav"]),
        "matched": matched(h, cases["1"]["full"]["avg_use"]),
        **alternatives(h, one),
        "peers": peers(other),
        "stress": stress(data, h),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main_file = args.folder / "decade-v5.json.gz"
    other = args.folder / "long-v4.json.gz"
    if args.output.resolve() == other.resolve() or (args.output.exists() and args.output.samefile(other)):
        raise ValueError("禁止覆盖对照快照")
    result = research(load_snapshot(main_file, DIGEST_V5), load_snapshot(other, DIGEST))
    save(result, args.output, main_file)
    for k, case in result["cases"].items():
        print(k, case["full"], case["annual"]["2021"]["total"])


if __name__ == "__main__":
    main()
