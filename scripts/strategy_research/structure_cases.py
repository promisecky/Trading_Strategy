"""结构假设与探查性补充信号分开命名，所有研究只使用同一快照的前缀。"""

from __future__ import annotations

from decade_checks import modify, prefix
from decade_design import UPPER
from decade_inputs import history
from focus import TRIO, compare
from selection import truncate
from shortlist import BUDGET, CUTOFF, rounds
from universe import SPECIAL, TRAIN

from portfolio.analysis.focus.breadth import DECLINES, DEFENSIVE, INDEX, LEVELS, event_returns, supplement, triggers
from portfolio.analysis.focus.ownership import BPS, exposure
from portfolio.analysis.focus.structure import Assets, alternatives

INCEPTION = "2016-09-29"  # 南方中证1000合同生效日，上市前留现金
CENTER = 0.04  # 已检查过历史的探索性阈值，不用于正式挑选
MAIN = "dynamic"
EXTRA = "breadth4"
SENSITIVITY = (MAIN, "cap250", "joint8", EXTRA, "standalone", "red_native")
KEEP = (MAIN, "cap250", "joint8", EXTRA, "standalone", "red_native", "red_hold", "original")


def scenarios(data: dict, reports: list[dict], mode: str = "base") -> tuple[list[str], dict[str, Assets]]:
    if mode != "base":
        data = dict(data, bars={c: modify(seq, mode) for c, seq in data["bars"].items()})
    assets, _, _ = history(data)
    dates = [b["date"] for b in data["market"] if b["date"] >= INCEPTION]
    if dates[0] != INCEPTION:
        raise ValueError("成立日不在交易日历中")
    variants = alternatives(assets, dates, reports, SPECIAL)
    variants["original"] = assets
    changes = event_returns(assets, [d for d in dates if d >= SPECIAL], data["market"])
    main = variants[MAIN]
    for depth in DECLINES:
        days = triggers(changes, depth)
        variants[f"breadth{round(depth * 100)}"] = supplement(main, assets, dates, days)
    for level in LEVELS:
        if level != DEFENSIVE:
            days = triggers(changes, CENTER, threshold=level)
            variants[f"level{round(level * BPS)}"] = supplement(main, assets, dates, days)
    variants["index"] = supplement(main, assets, dates, triggers(changes, CENTER, INDEX))
    variants["no_red_filter"] = supplement(main, assets, dates, triggers(changes, CENTER, None))
    variants["standalone"] = supplement(main, assets, dates, triggers(changes, CENTER), True)
    return dates, variants


def run(assets: Assets, dates: list[str], name: str, keep: bool = False) -> dict:
    plan = {d[:4]: TRIO for d in dates}
    fraction = BUDGET if name == "original" else UPPER
    result = compare(assets, dates, plan, fraction, keep)
    if keep:
        result["rounds"] = rounds(assets, result["base"]["book"])
    return result


def suite(variants: dict[str, Assets], dates: list[str], reports: list[dict]) -> dict:
    result = {}
    for name, assets in variants.items():
        item = run(assets, dates, name, True)
        book = item["base"]["book"]
        item["peak"] = exposure(book, {c: a.bars for c, a in assets.items()}, reports)
        if name not in KEEP:
            item["base"].pop("book")
        result[name] = item
    return result


def cutoffs(data: dict, reports: list[dict], complete: dict, variants: dict[str, Assets]) -> dict:
    checks = {}
    for cutoff in (TRAIN, CUTOFF):
        prior = [r for r in reports if r["published"] <= cutoff]
        dates, reduced = scenarios(truncate(data, cutoff), prior)
        for name in KEEP:
            small = reduced[name]
            for c, rule in TRIO.items():
                actual = variants[name][c]
                old = {d: v for d, v in actual.events[rule].items() if d <= cutoff}
                if old != small[c].events[rule] or any(actual.features[d] != f for d, f in small[c].features.items()):
                    raise ArithmeticError(f"{cutoff} {name} {c} 信号或仓位变化")
            record = run(small, dates, name, True)
            prefix(complete[name]["base"]["book"], record["base"]["book"])
            checks[cutoff + "/" + name] = len(dates)
    return checks
