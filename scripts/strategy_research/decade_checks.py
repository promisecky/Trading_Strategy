"""三只专项挑战。联合删除同一轮行情的盈利，复算新资金路径。诊断项不参与筛选。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from decade_design import ENTRY, Trial, passive, replay
from decade_inputs import BEGIN, history
from focus import START_TEST, TRIO, evaluate
from selection import truncate
from shortlist import BUDGET, CUTOFF, LATE, SLIPPAGE
from universe import SPECIAL, TRAIN

from portfolio.analysis.focus.profiles import FAST, HOLD, LOT, MONTH, NATIVE, Asset
from portfolio.analysis.focus.refine import INCOME, SMALL, TECH, Design, adjust

WINDOWS = {"decade": BEGIN, "common": SPECIAL, "review": START_TEST}
# 窗口在第一笔信号日锚定，避免连锁合并。最多去掉三个贡献最大的市场阶段。
DROP_COUNT = 3
MATCH_STEPS = 9  # 单槽预算精度约 0.07 个百分点


def prefix(full: dict, partial: dict) -> None:
    """检查逐日账本，交易和撤单不能在后续数据到达时被改写。"""
    end = partial["dates"][-1]
    for k in ("dates", "nav", "ledger"):
        if partial[k] != full[k][: len(partial["dates"])]:
            raise ArithmeticError(f"{end} 历史 {k} 被改写")
    for k in ("trades", "missed"):
        if partial[k] != [t for t in full[k] if t["date"] <= end]:
            raise ArithmeticError(f"{end} 历史 {k} 被改写")


def check_cutoffs(data: dict, full: dict, trials: dict[str, Trial], main: dict[str, Asset]) -> list[str]:
    results = []
    for cutoff in (TRAIN, CUTOFF):
        assets, dates, _ = history(truncate(data, cutoff))
        for name, t in trials.items():
            if "book" not in full[name]["base"]:
                continue
            old = adjust(assets, dates, t[0])
            new = adjust(main, full[name]["base"]["book"]["dates"], t[0])
            for c, rule in TRIO.items():
                target = {d: v for d, v in new[c].events[rule].items() if d <= cutoff}
                if old[c].events[rule] != target:
                    raise ArithmeticError(f"{name} 历史信号变化")
            result = replay(assets, dates, t, BEGIN, True)
            prefix(full[name]["base"]["book"], result["base"]["book"])
            results.append(f"{cutoff}/{name}")
    return results


def clusters(rows: list[dict], dates: list[str]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    index = {d: i for i, d in enumerate(dates)}
    for row in sorted(rows, key=lambda t: t["signal"]):
        if not groups or index[row["signal"]] - index[groups[-1][0]["signal"]] >= MONTH:
            groups.append([])
        groups[-1].append(row)
    return sorted(groups, key=lambda g: -sum(t["profit"] for t in g))


def delete_waves(assets: dict[str, Asset], dates: list[str], rows: list[dict], fraction: str) -> list[dict]:
    simulated = assets.copy()
    outcomes = []
    for group in clusters(rows, dates)[:DROP_COUNT]:
        for row in group:
            c = row["code"]
            rule = TRIO[c]
            a = simulated[c]
            events = {d: v for d, v in a.events[rule].items() if d != row["signal"]}
            simulated[c] = replace(a, events={**a.events, rule: events})
        keys = [(t["code"], t["signal"]) for t in group]
        outcomes.append({"dropped": keys, **passive(simulated, dates, TRIO, fraction)})
    return outcomes


def near_use(assets: dict[str, Asset], dates: list[str], target: float) -> dict:
    """仅在回测结束后匹配平均仓位。不能把反推的资金比例用作历史可交易参数。"""
    low, high = 0.0, 1.0
    results = []
    for _ in range(MATCH_STEPS):
        fraction = (low + high) / 2
        result = passive(assets, dates, TRIO, str(fraction))
        results.append({"budget": fraction, **result})
        if result["avg_use"] < target:
            low = fraction
        else:
            high = fraction
    return min(results, key=lambda x: abs(x["avg_use"] - target))


def challenge(assets: dict[str, Asset], dates: list[str], trial: Trial, main: dict) -> dict:
    spec, fraction = trial
    selected = adjust(assets, dates, spec)
    flat = adjust(assets, dates, replace(spec, budget=Design().budget))
    controls = {
        "hold60": passive(assets, dates, dict.fromkeys(TRIO, HOLD), BUDGET),
        "break60pct": passive(assets, dates, dict.fromkeys(TRIO, FAST), BUDGET),
        "red_native": passive(selected, dates, {**TRIO, INCOME: NATIVE}, fraction),
        "original_match": near_use(assets, dates, main["base"]["avg_use"]),
        "filtered_match": near_use(flat, dates, main["base"]["avg_use"]),
        "drop": delete_waves(selected, dates, main["rounds"], fraction),
    }
    for c in (SMALL, INCOME, TECH):
        controls["omit_" + c] = passive(selected, dates, {k: v for k, v in TRIO.items() if k != c}, fraction)
    for k, setup in (("late", LATE), ("fees", SLIPPAGE)):
        result = evaluate(
            selected, dates, {d[:4]: TRIO for d in dates}, replace(setup, capital_fraction=Decimal(fraction))
        )
        result.pop("book")
        controls[k] = result
    return controls


def modify(seq: list[dict], mode: str) -> list[dict]:
    if mode == "volume":
        return [dict(b, volume=b["check_units"] / LOT) for b in seq]
    if mode == "absent":
        return [dict(b, shares=None) for b in seq]
    if mode == "delay":
        # 仅改变信息可用日，折算仍按实际生效日入账。
        result = []
        for i, bar in enumerate(seq):
            previous = seq[i - 1] if i else {}
            row = dict(bar, shares=previous.get("shares"))
            row.pop("share_ratio", None)
            if "share_ratio" in previous:
                row["share_ratio"] = previous["share_ratio"]
            result.append(row)
        return result
    raise ValueError("未知输入扰动")


def perturb(data: dict, trials: dict[str, Trial]) -> dict:
    results = {}
    for mode in ("volume", "delay", "absent"):
        bars = {c: modify(seq, mode) for c, seq in data["bars"].items()}
        assets, dates, _ = history(dict(data, bars=bars))
        results[mode] = {
            w: {key: replay(assets, dates, trials[key], start) for key in ("original", "shadow")}
            for w, start in WINDOWS.items()
        }
    return results


def neighbours(assets: dict[str, Asset], dates: list[str]) -> dict:
    return {k: replay(assets, dates, (spec, BUDGET), SPECIAL) for k, spec in ENTRY.items()}
