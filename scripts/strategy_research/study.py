"""共同资金、共同交易区间的配对实验，按交易日联合抽样，保留跨标的相关性。"""

from __future__ import annotations

import math
from datetime import date
from random import Random
from statistics import fmean, stdev

from signals import HOLD, Signals
from verify import verify_book, verify_schedule

from portfolio.analysis.research.ledger import Terms, replay
from portfolio.analysis.research.rounds import audit_rounds

YEAR = 365.25
SESSIONS = 243
BLOCK = 20  # 约一交易月
DRAWS = 5000
SEED = 20261216
PERCENT = 100
TAIL = 0.025


def metrics(nav: list[float], dates: list[str]) -> dict:
    """现金初值 1 也参与日回撤，首日持有成本不能漏掉。"""
    yrs = (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days / YEAR
    if yrs <= 0 or len(nav) != len(dates):
        raise ValueError("回测至少需要两个对齐的交易日")
    r = [b / a - 1 for a, b in zip([1.0, *nav], nav)]
    peak, dip = 1.0, 0.0
    for x in nav:
        peak = max(peak, x)
        dip = min(dip, x / peak - 1)
    sigma = stdev(r)
    values = {
        "total": PERCENT * (nav[-1] - 1),
        "cagr": PERCENT * (nav[-1] ** (1 / yrs) - 1),
        "mdd": PERCENT * dip,
        "sharpe": math.sqrt(SESSIONS) * fmean(r) / sigma if sigma else 0.0,
    }
    return {k: round(x, 3) for k, x in values.items()}


def paired(a: list[float], b: list[float]) -> list[float]:
    """循环分块自助法。结果为年化对数收益差的 95% 区间，单位为百分点。"""
    if len(a) != len(b) or len(a) < BLOCK:
        raise ValueError("配对样本不完整")
    spread = [math.log(x / y) for x, y in zip(a, b)]
    delta = [x - y for x, y in zip(spread, [0.0, *spread])]
    n = len(delta)
    rng = Random(SEED)
    samples = []
    rolling = delta * 2
    blocks = [sum(rolling[i : i + BLOCK]) for i in range(n)]
    whole, remainder = divmod(n, BLOCK)
    for _ in range(DRAWS):
        value = sum(blocks[rng.randrange(n)] for _ in range(whole))
        i = rng.randrange(n)
        value += sum(rolling[i : i + remainder])
        samples.append(PERCENT * SESSIONS * value / n)
    samples.sort()
    return [round(samples[int(DRAWS * f)], 2) for f in (TAIL, 1 - TAIL)]


def experiment(
    data: dict, source: Signals, model: str, codes: tuple, start_date: str, end_date: str, terms: Terms
) -> dict:
    dates = [d for d in source.dates if start_date <= d <= end_date]
    if not dates or dates[0] != start_date or dates[-1] != end_date:
        raise ValueError("指定端点未完整覆盖")
    results = {}
    for c in codes:
        orders = source.generate(c, model)
        book = replay(data["bars"][c], orders, dates, terms, passive=model == HOLD)
        verify_schedule(orders, dates, book["fills"], terms, passive=model == HOLD)
        items = list(book["nav"].values())
        results[c] = {
            **metrics(items, dates),
            "nav": items,
            "exposure": list(book["exposure"].values()),
            "fills": book["fills"],
            "rounds": audit_rounds(source.rows[c], dates, book["fills"], items),
            "receivable": book["receivable"],
            "units": book["units"],
        }
    checks = sum(verify_book(data["bars"][c], dates, b, terms) for c, b in results.items())
    return {**aggregate(results, dates), "verified": checks}


def aggregate(results: dict, dates: list[str]) -> dict:
    nav = [fmean(day) for day in zip(*(r["nav"] for r in results.values()))]
    exposure = [
        sum(r["nav"][i] * r["exposure"][i] for r in results.values()) / (len(results) * x) for i, x in enumerate(nav)
    ]
    return {
        **metrics(nav, dates),
        "avg_invested": round(PERCENT * fmean(exposure), 2),
        "buys": sum(f["action"] == "BUY" for r in results.values() for f in r["fills"]),
        "dates": dates,
        "nav": nav,
        "by_code": results,
    }


def omit_one(first: dict, second: dict) -> dict:
    """逐只剔除，比较两版年化差，识别收益是否单独由一个标的驱动。"""

    def without(result: dict, code: str) -> float:
        keep = {c: item for c, item in result["by_code"].items() if c != code}
        return aggregate(keep, result["dates"])["cagr"]

    return {c: round(without(first, c) - without(second, c), 3) for c in first["by_code"]}
