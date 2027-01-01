"""P15. 从六个时钟的独立目标开始，回撤降预算，合并后按投票和启动保护筛选轮换。

2026 年 6 月半导体信号重叠放大了盈利，也可能放大损失。信号归属与实际份额必须分开。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

SAFE = "511010"
SLOTS = 5
CLOCKS = 6
SOFT, HARD, FLOOR = 0.05, 0.15, 0.25  # 原时钟前日回撤线性降预算
BAND = 0.03  # 风险预算下降与单券偏离带
LIFE, START = 12, 2  # 启动期保护，双破或连续失锚提前解除
MULTIPLE = 2.0  # 替代品的成交额中位数倍数


@dataclass
class Clock:
    peak: float = 0
    last: float = 0
    target: dict[str, float] = field(default_factory=dict)

    def update(self, attack: bool, nav: float, proposal: dict | None) -> None:
        dd = 1 - self.last / self.peak if self.peak else 0
        self.last, self.peak = nav, max(self.peak, nav)
        if proposal is None:
            return
        scale = 1 - (1 - FLOOR) * min(1, max(0, (dd - SOFT) / (HARD - SOFT)))
        self.target = {k: v * scale for k, v in proposal.items()}
        if not attack and SAFE in proposal:
            self.target[SAFE] += sum(proposal.values()) - sum(self.target.values())


@dataclass
class Signal:
    target: dict[str, float]
    votes: Counter[str]
    attack: set[str]
    cautious: bool


def combine(rows: list[dict]) -> list[Signal | None]:
    clocks = [Clock() for _ in range(CLOCKS)]
    previous = CLOCKS
    result: list[Signal | None] = []
    for row in rows:
        votes: Counter[str] = Counter()
        weights: Counter[str] = Counter()
        attack: set[str] = set()
        defensive = 0
        changed = False
        if len(row["clocks"]) != CLOCKS:
            raise ValueError("missing clock")
        for clock, (active, nav, proposal) in zip(clocks, row["clocks"]):
            clock.update(active, nav, proposal)
            defensive += int(not active)
            changed |= proposal is not None
            if active:
                attack.update(clock.target)
            weights.update(clock.target)
            votes.update(clock.target.keys())
        selected = sorted(weights, key=lambda k: (-weights[k], k))[:SLOTS]
        ratio = sum(weights.values()) / sum(weights[k] for k in selected) if selected else 1.0
        goals = {k: weights[k] * ratio / CLOCKS for k in selected}
        result.append(Signal(goals, votes, attack, defensive > previous) if changed else None)
        previous = defensive
    return result


def protected(rows: list[dict], code: str, entry: int, today: int) -> bool:
    if today - entry >= LIFE:
        return False
    initial = rows[entry - 1]["features"][code]
    if initial[3] != START:
        return False
    price, relative = initial[7]
    lost = False
    for j in range(entry + 1, today):
        current = rows[j]["features"][code]
        below = current[5] < price and current[6] < relative
        if current[4] or (below and lost):
            return False
        lost = below
    return True


def choose(
    rows: list[dict],
    today: int,
    signal: Signal,
    entries: dict[str, int],
    exposure: dict[str, float],
    value: float,
    marks: dict[str, float],
) -> dict[str, float]:
    goals = signal.target.copy()
    shrink = sum(v for k, v in exposure.items() if k != SAFE) / value - sum(w for k, w in goals.items() if k != SAFE)
    if signal.cautious or shrink >= BAND or not goals:
        return goals
    exits = sorted((k for k in exposure if k not in goals and k != SAFE), key=lambda k: (-signal.votes[k], k))
    buys = sorted(
        (k for k, w in goals.items() if k not in exposure and k != SAFE and k in signal.attack and w >= BAND),
        key=lambda k: (-goals[k], k),
    )
    for old, new in zip(exits, buys):
        if old not in signal.attack or old not in marks or new not in marks:
            continue
        if signal.votes[new] <= signal.votes[old] or protected(rows, old, entries[old], today):
            goals[old] = min(goals.pop(new), marks[old] / value)
    return goals


def allocate(
    goals: dict[str, float],
    signal: Signal,
    row: dict,
    held: set[str],
    frozen: dict[str, str],
    value: float,
    retain: bool,
) -> dict[str, dict[str, float]]:
    """现有信号沿用载体。仅用已知容量与合格同类关系，禁止用次日成交量选券。"""
    cap = {k: f[2] for k, f in row["features"].items()}
    peers = row["similar"]
    reserved = set(goals) | held | set(frozen)
    links: dict[str, dict[str, float]] = {}
    ranked = sorted(goals, key=lambda k: (-goals[k], k))
    for k in ranked:
        y = frozen.get(k, k)
        if k not in frozen and k not in held and k in signal.attack and k != SAFE:
            if cap[k] <= 0:
                continue
            if cap[k] < goals[k] * value:
                options = [t for t, _ in peers.get(k, []) if t not in reserved and cap[t] >= MULTIPLE * cap[k]]
                y = max(options, key=lambda t: (cap[t], t), default=k)
        links.setdefault(y, {})[k] = goals[k]
        reserved.add(y)
    if retain:
        for k in ranked:
            if k in frozen or k in held or k not in signal.attack or k == SAFE or set(links.get(k, {})) != {k}:
                continue
            options = [
                t
                for t, _ in peers.get(k, [])
                if t in held and t not in goals and t not in links and t in signal.attack and cap[t] >= goals[k] * value
            ]
            if options:
                y = max(options, key=lambda t: (cap[t], t))
                links[y] = links.pop(k)
    return links
