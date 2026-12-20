"""三只 ETF 从最早基金成立日开始的真实交易窗口、穿透持仓与结构反例。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from breadth_peers import peers, prices
from champion import load_snapshot, save
from decade_checks import delete_waves
from decade_design import UPPER
from decade_inputs import BEGIN, DIGEST_V5, LISTED, verify
from focus import START_TEST
from structure_cases import EXTRA, INCEPTION, MAIN, SENSITIVITY, cutoffs, run, scenarios, suite
from study import paired
from universe import DIGEST, SPECIAL

from portfolio.analysis.focus.breadth import DECLINES, event_returns, study_events
from portfolio.analysis.focus.ownership import ownership
from portfolio.analysis.focus.refine import BUY, NATIVE, SMALL
from portfolio.analysis.focus.structure import Assets, risk_summary

FACTS_SHA = "b3171ebd2a39c1124a8a646ad914ec1b1d67b1e0c242bae8e2676361d684518f"
STARTS = (INCEPTION, SPECIAL, START_TEST)
VARY = ("original", MAIN, EXTRA)


def anchors(dates: list[str], variants: dict[str, Assets]) -> dict:
    a = variants["original"]
    warm = min(a[SMALL].features)
    first = min(d for d, action in a[SMALL].events[NATIVE].items() if action == BUY)
    starts = {*STARTS, *LISTED.values(), BEGIN, warm, first, max(min(x.features) for x in a.values())}
    starts.update(d for i, d in enumerate(dates) if i > 0 and d[:4] != dates[i - 1][:4])
    result = {}
    for start in sorted(starts):
        sample = [d for d in dates if d >= start]
        if sample[0] != start:
            raise ValueError("起点非交易日")
        result[start] = {k: run(variants[k], sample, k)["base"] for k in VARY}
    return result


def delayed(data: dict, reports: list[dict]) -> dict:
    result = {}
    for mode in ("delay", "absent"):
        dates, variants = scenarios(data, reports, mode)
        for start in STARTS:
            sample = [d for d in dates if d >= start]
            result[mode + "/" + start] = {k: run(variants[k], sample, k) for k in SENSITIVITY}
    return result


def window(dates: list[str], variants: dict[str, Assets], reports: list[dict]) -> dict:
    cases = suite(variants, dates, reports)
    baseline = cases[MAIN]["base"]["book"]["nav"]
    difference = {
        k: paired(cases[k]["base"]["book"]["nav"], baseline) for k in ("cap250", "joint8", EXTRA, "red_native")
    }
    dropped = {k: delete_waves(variants[k], dates, cases[k]["rounds"], UPPER) for k in (MAIN, EXTRA)}
    return {"days": len(dates), "cases": cases, "intervals": difference, "drop": dropped}


def experiment(data: dict, facts: dict, reference: dict) -> dict:
    verify(data)
    audit = ownership(facts, data["bars"])
    reports = facts["quarterly"]
    dates, variants = scenarios(data, reports)
    original = variants["original"]
    common = [d for d in dates if d >= SPECIAL]
    changes = event_returns(original, common, data["market"])
    alternate, px = prices(reference)
    if dates[-1] != alternate[-1]:
        raise ValueError("外推检查的截止日不一致")
    windows = {d: window([t for t in dates if t >= d], variants, reports) for d in STARTS}
    return {
        "hashes": [DIGEST_V5, FACTS_SHA, DIGEST],
        "ownership": audit,
        "periods": windows,
        "risk": risk_summary(original, common),
        "events": {str(h): study_events(original, common, changes, h) for h in DECLINES},
        "peers": {str(h): peers(alternate, px, h) for h in DECLINES},
        "anchors": anchors(dates, variants),
        "flow": delayed(data, reports),
        "checks": cutoffs(data, reports, windows[INCEPTION]["cases"], variants),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    files = {"decade-v5.json.gz": DIGEST_V5, "facts-v6.json.gz": FACTS_SHA, "long-v4.json.gz": DIGEST}
    paths = [args.folder / f for f in files]
    if any(p.resolve() == args.output.resolve() or (args.output.exists() and args.output.samefile(p)) for p in paths):
        raise ValueError("禁止覆盖任一冻结输入")
    result = experiment(*(load_snapshot(p, files[p.name]) for p in paths))
    for d, item in result["periods"].items():
        for k in VARY:
            s = item["cases"][k]["base"]
            print(d, k, s["cagr"], s["mdd"], s["avg_use"])
    save(result, args.output, paths[0])


if __name__ == "__main__":
    main()
