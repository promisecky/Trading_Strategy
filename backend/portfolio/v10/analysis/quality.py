"""两宽基恢复后的追加预算。2024年1月的下跌仍有后续风险，不让当日反弹直接抬高自身评分。
用前60个对数收益估算冲击，同伴只读取行情，本基金使用滞后一期的份额变化。
"""

from __future__ import annotations

from math import log, sqrt
from statistics import fmean, stdev

from portfolio.analysis.research.prices import continuous

WEEK, MONTH, QUARTER, LOOK = 5, 20, 60, 120
STEP, MEMORY = 3, 10  # 反弹观察与恐慌记忆
SCALE, SIDE, HALF = 2.0, 0.2, 0.5  # 两倍波动为满分，成交占两成
PEERS = ("510300", "510500")


def _clip(value: float) -> float:
    return max(0.0, min(1.0, value))


def _rank(v: float, group: list[float]) -> float:
    return (sum(x < v for x in group) + HALF * group.count(v)) / len(group)


def flows(rows: list[dict]) -> list[float]:
    last: list[float] = []
    archive: list[float] = []
    out = []
    for b in rows:
        value = b.get("shares")
        weight = HALF
        if not value:
            last, archive = [], []
        else:
            ratio = b.get("share_ratio", 1.0)
            last = [v * ratio for v in last]
            if len(last) >= WEEK:
                change = value / last[-WEEK] - 1
                if len(archive) >= QUARTER and change:
                    weight += HALF * _rank(abs(change), archive) * (1 if change > 0 else -1)
                archive = (archive + [abs(change)])[-LOOK:]
            last = (last + [value])[-WEEK:]
        out.append(weight)
    return out


def _repair(seq: list[dict], p: list[float], i: int, vol: float) -> float:
    short = seq[i + 1 - STEP : i + 1]
    low = min(t["low"] for t in short)
    high = max(t["high"] for t in short)
    location = (p[i] - low) / (high - low) if high > low else HALF
    speed = log(p[i] / p[i - STEP]) - log(p[i - STEP] / p[i - STEP * 2])
    fade = _clip(speed / (SCALE * vol * sqrt(STEP)))
    bounce = _clip(log(p[i] / min(p[i - WEEK + 1 : i + 1])) / (SCALE * vol))
    return fmean((fade, location, bounce))


def points(bars: list[dict]) -> dict:
    seq = continuous(bars)
    p = [b["close"] for b in seq]
    ret = [log(y / x) for x, y in zip(p, p[1:])]
    volume = [b["volume"] * b["close"] for b in bars]
    flow = flows(bars)
    shocks = []
    votes = []
    out = {}
    prior = HALF
    for i in range(QUARTER + 1, len(seq)):
        vol = stdev(ret[i - QUARTER - 1 : i - 1])
        if not vol:
            continue
        fast, slow = (_clip(log(p[i - n] / p[i]) / (SCALE * vol * sqrt(n))) for n in (WEEK, MONTH))
        rank = _rank(volume[i], volume[max(0, i - LOOK) : i])
        shocks.append((1 - SIDE) * HALF * (fast + slow) + SIDE * rank * max(fast, slow))
        panic = max(shocks[-MEMORY:])
        repair = _repair(seq, p, i, vol)
        votes.append(sqrt(panic * repair))
        out[bars[i]["date"]] = (panic, prior, repair, max(votes[-WEEK:]))
        prior = flow[i]
    return out


def scores(inputs: dict) -> dict:
    raw = {c: points(rows) for c, rows in inputs.items()}
    out: dict = {}
    for c, series in raw.items():
        if c in PEERS:
            continue
        out[c] = {}
        for d, (panic, flow, repair, _) in series.items():
            others = [a[d][3] for k, a in raw.items() if k != c and d in a]
            peer = fmean(others) if others else HALF
            # 冻结版中自身修复项中性化，避免重复奖励已经满足的突破。
            out[c][d] = _clip(fmean((panic, repair, flow, peer)) + (HALF - repair) / 4)
    return out
