"""按冻结协议运行候选，输入先做物理截断。禁止通过 2026 年结果回选。"""

from __future__ import annotations

from decimal import Decimal

from signals import CODES, DAILY, DEDICATED, HYBRID, Signals
from study import experiment, metrics

from portfolio.analysis.research.adaptive import RULES, WEEKLY_RULE, apply_rules, market_states
from portfolio.analysis.research.ledger import Terms
from portfolio.analysis.research.trend import DAILY_ONLY, trend_signals

BEGIN = "2023-01-03"
EARLY_END = "2024-12-31"
TRAIN_END = "2025-12-31"
COMMON = "2025-04-01"
FINAL_END = "2026-12-15"
SEASONED = tuple(c for c in CODES if c not in ("159352", "563300", "589680"))
BASE = Terms()
STRESS = Terms(delay=2, fee=Decimal("0.002"))
SCENARIOS = {"base": BASE, "stress": STRESS}
BUDGETS = (20, 25, 30)  # 年化波动率预算百分数
BASE_LIMIT = 15.0
STRESS_LIMIT = 20.0
LOSS_PENALTY = 0.5  # 每 2 个百分点的最大回撤折合 1 个百分点年化收益
CANDIDATES = tuple(f"{r}-{b}" for b in BUDGETS for r in RULES)
STAT_FIELDS = ("cagr", "total", "mdd", "sharpe", "buys", "avg_invested", "verified")


def truncate(data: dict, end_date: str) -> dict:
    """在构造信号之前同时截断原始排名序列、指数、ETF 和权益事件。"""
    return {
        "schema": data["schema"],
        "market": [b for b in data["market"] if b["date"] <= end_date],
        "ranks": [b for b in data["ranks"] if b["date"] <= end_date],
        "bars": {c: [b for b in seq if b["date"] <= end_date] for c, seq in data["bars"].items()},
    }


class Candidates(Signals):
    """所有候选共享同一份行情，主情景只获取上一交易日的融资与份额数据。"""

    def __init__(self, data: dict, lag: int = 1) -> None:
        super().__init__(data, lag=lag)
        self.states = market_states(data["market"])
        self.breakouts = {c: trend_signals(self.rows[c], mode=DAILY_ONLY) for c in CODES}

    def generate(self, code: str, model: str) -> list[dict]:
        if "-" not in model:
            return super().generate(code, model)
        rule, budget = model.split("-")
        primary = super().generate(code, HYBRID if rule == WEEKLY_RULE else DAILY)
        extra = self.breakouts[code] if code in DEDICATED else []
        return apply_rules(self.rows[code], primary, extra, self.states, rule, int(budget) / 100)


def summary(result: dict) -> dict:
    return {k: result[k] for k in STAT_FIELDS}


def period(result: dict, year: str) -> dict:
    """使用上个交易日权益作起点，年度内回撤峰值从该起点重新计数。"""
    dates = result["dates"]
    i = next(i for i, d in enumerate(dates) if d.startswith(year))
    end = max(i for i, d in enumerate(dates) if d.startswith(year)) + 1
    initial = result["nav"][i - 1] if i else 1.0
    nav = [x / initial for x in result["nav"][i:end]]
    values = metrics(nav, dates[i:end])
    return {k: values[k] for k in ("total", "mdd")}


def rating(base: dict, stress: dict) -> dict:
    eligible = base["mdd"] >= -BASE_LIMIT and stress["mdd"] >= -STRESS_LIMIT
    score = min(base["cagr"], stress["cagr"]) + LOSS_PENALTY * min(base["mdd"], stress["mdd"])
    return {"eligible": eligible, "score": round(score, 4)}


def rank_candidates(data: dict, end_date: str) -> dict:
    if end_date not in (EARLY_END, TRAIN_END):
        raise ValueError("只允许在冻结的筛选区间内排名")
    packet = truncate(data, end_date)
    source = Candidates(packet)
    leaderboard = {}
    for name in CANDIDATES:
        cases = {k: experiment(packet, source, name, SEASONED, BEGIN, end_date, t) for k, t in SCENARIOS.items()}
        stats = {k: summary(r) for k, r in cases.items()}
        years = sorted({d[:4] for d in cases["base"]["dates"]})
        annual = {year: period(cases["base"], year) for year in years}
        leaderboard[name] = {**stats, **rating(**stats), "annual": annual}
    passed = [m for m in CANDIDATES if leaderboard[m]["eligible"]]
    if not passed:
        raise ValueError("无满足风险门槛的候选")
    winner = max(passed, key=lambda n: leaderboard[n]["score"])
    return {"winner": winner, "end_date": end_date, "ranking": leaderboard}
