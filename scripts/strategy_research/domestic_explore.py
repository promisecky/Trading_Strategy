"""首轮结果已知。剔除黄金盈利大单及震荡区间反例，禁止将事后视角带回原决策。"""

from __future__ import annotations

from dataclasses import replace

from domestic_diagnostics import audit_result
from domestic_plans import Plan, Tape, run
from resilience_timing import PRESSURE
from study import metrics

from portfolio.analysis.focus.domestic.history import GOLD
from portfolio.analysis.focus.profiles import MONTH

MULTIPLES = (0.5, 1.0, 2.0)  # 对照一日噪声的半倍、原值与双倍
REMOVE = (1, 2)  # 最好一轮、最好两轮
PAIR = "pair_bond_200"


def _skip(tape: Tape, plan: Plan, row: dict) -> list[dict]:
    winners = sorted(
        (x for x in row["cycles"] if x["code"] == GOLD and x["profit"] > 0),
        key=lambda x: -x["profit"],
    )
    result = []
    for n in REMOVE:
        if n > len(winners):
            continue
        ranges = tuple((t["signal"], t["exit"] or tape.dates[-1]) for t in winners[:n])
        b, _, _ = run(tape, replace(plan, skip_gold=ranges))
        if any(GOLD in u["units"] and any(l <= d <= r for l, r in ranges) for u, d in zip(b["ledger"], tape.dates)):
            raise ArithmeticError("剔除期内仍持有黄金")
        result.append({"removed": ranges, **metrics(b["nav"], tape.dates), "final": b["ledger"][-1]["value"]})
    return result


def explore(tape: Tape, plans: dict[str, Plan], cases: dict) -> dict:
    removed = {key: _skip(tape, plans[key], cases[key]) for key in (PAIR, "gold_20_200")}
    bands = {}
    for multiple in MULTIPLES:
        gold, bond = plans[PAIR].extras
        plan = Plan((replace(gold, band=multiple), bond))
        b, a, e = run(tape, plan)
        row = audit_result(b, a, tape.source, cases["base"]["book"], e)
        row.pop("book")
        row["removed"] = _skip(tape, plan, row)
        row["cost"] = metrics(run(tape, plan, PRESSURE)[0]["nav"], tape.dates)
        offsets = []
        for i in range(MONTH):
            shifted = replace(plan, extras=tuple(replace(x, offset=i) for x in plan.extras))
            offsets.append(metrics(run(tape, shifted)[0]["nav"], tape.dates))
        row["offsets"] = offsets
        bands[str(multiple)] = row
    return {"removed": removed, "bands": bands}
