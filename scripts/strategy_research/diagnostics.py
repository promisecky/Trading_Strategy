"""复核冻结版本。仅事后诊断依赖程度，结果不反馈到排名或买卖点。"""

from __future__ import annotations

from math import fsum, isclose, sqrt

from champion import WINNER
from selection import BASE, BEGIN, COMMON, FINAL_END, SEASONED, Candidates, summary, truncate
from signals import CODES, DAILY
from study import aggregate, experiment, paired

from portfolio.analysis.research.trend import LOOKBACK, SESSIONS

WEIGHT_TOL = 1e-10  # 两种收益计算方式仅容许浮点误差
BUDGET = 0.30  # 冻结策略独立校验值
DROPS = (1, 3)  # 删除最佳一轮和前三轮，估计收益集中度


def verify_weights(data: dict, source: Candidates) -> int:
    """以原始相邻行情、折算与除息重建收益，分开求样本方差，独立检查信号日期和权重。"""
    count = 0
    for code in CODES:
        bars = data["bars"][code]
        dates = {b["date"]: i for i, b in enumerate(bars)}
        returns = [b["close"] * b.get("split", 1) / (a["close"] - b.get("dps", 0)) - 1 for a, b in zip(bars, bars[1:])]
        orders = source.generate(code, WINNER)
        entries = [t for t in orders if t["action"] == "BUY"]
        expected = [
            t["date"] for t in source.generate(code, DAILY) if t["action"] == "BUY" and dates[t["date"]] >= LOOKBACK
        ]
        if expected != [t["date"] for t in entries]:
            raise ArithmeticError(f"{code} 入场日期发生变化")
        for t in entries:
            i = dates[t["date"]]
            sample = returns[i - LOOKBACK : i]
            mean = fsum(sample) / LOOKBACK
            sigma = sqrt(fsum((x - mean) ** 2 for x in sample) * SESSIONS / (LOOKBACK - 1))
            weight = min(1.0, BUDGET / sigma) if sigma else 1.0
            if not isclose(weight, t["weight"], rel_tol=0.0, abs_tol=WEIGHT_TOL):
                raise ArithmeticError(f"{code} {t['date']} 仓位复算不符")
            count += 1
    return count


def verify_history(data: dict, source: Candidates) -> int:
    """逐月物理截断，覆盖训练和复核期。对照所有在当时进入相应样本的账户。"""
    dates = source.dates
    cuts = [d for d, n in zip(dates, dates[1:]) if BEGIN <= d < FINAL_END and d[:7] != n[:7]]
    complete = {c: source.generate(c, WINNER) for c in CODES}
    checked = 0
    for day in cuts:
        subset = Candidates(truncate(data, day))
        for c in CODES if day >= COMMON else SEASONED:
            expected = [t for t in complete[c] if t["date"] <= day]
            if subset.generate(c, WINNER) != expected:
                raise ArithmeticError(f"{day} {c} 未来数据影响历史决策")
            checked += 1
    return checked


class Omitted(Candidates):
    """省去指定整轮买卖后重新计算剩余资金能买多少份。删除对象由事后收益指定。"""

    def __init__(self, data: dict) -> None:
        super().__init__(data)
        self.omitted: set[tuple[str, str]] = set()

    def generate(self, code: str, model: str) -> list[dict]:
        orders = []
        skip = False
        for t in super().generate(code, model):
            if t["action"] == "BUY":
                skip = (code, t["date"]) in self.omitted
            if not skip:
                orders.append(t)
        return orders


def drop_rounds(data: dict, main: dict, source: Omitted) -> dict:
    complete: list[tuple[float, str, str]] = []
    for c, r in main["by_code"].items():
        mapping = {t["date"]: t["signal"] for t in r["fills"] if t["action"] == "BUY"}
        complete.extend((row["account_return_pct"], c, mapping[row["entry"]]) for row in r["rounds"] if row["exit"])
    complete.sort(reverse=True)
    dates = main["dates"]
    diagnostics = {}
    for n in DROPS:
        source.omitted = {(c, d) for _, c, d in complete[:n]}
        trial = experiment(data, source, WINNER, tuple(main["by_code"]), dates[0], dates[-1], BASE)
        if trial["buys"] != main["buys"] - n:
            raise ArithmeticError("删除的轮数与指定数量不符")
        diagnostics[str(n)] = {**summary(trial), "excluded": complete[:n]}
    return diagnostics


def robustness(main: dict, refs: dict) -> dict:
    values = {}
    for c in main["by_code"]:
        subset = {k: b for k, b in main["by_code"].items() if k != c}
        result = aggregate(subset, main["dates"])
        values[c] = {k: result[k] for k in ("cagr", "mdd")}
    intervals = {}
    for key, ref in refs.items():
        if main["dates"] != ref["dates"]:
            raise ValueError("收益差比较区间未对齐")
        intervals[key] = paired(main["nav"], ref["nav"])
    return {"without_one": values, "paired_log_ci": intervals}
