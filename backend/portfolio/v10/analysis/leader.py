"""R22 双宽基与黄金。2024年1月中证1000单独试底后续跌，科创预热后要求相互确认。
2025年4月两只基金争抢现金，申请追加时必须核对真实成交、浮盈和剩余额度。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from statistics import fmean

from portfolio.analysis.focus.continuous.execution import State
from portfolio.analysis.focus.domestic.history import GOLD
from portfolio.analysis.focus.profiles import QUARTER, Asset, feature
from portfolio.analysis.focus.refine import BUY, SELL, SMALL, TECH, confirm, recent_buys
from portfolio.analysis.research.prices import continuous
from portfolio.v10.analysis.model import MAX_TICKET, TERMS, Replay
from portfolio.v10.analysis.quality import HALF, MONTH, WEEK, scores

VERSION = "R22"
PAIR = (SMALL, TECH)
LABELS = {
    SMALL: "中证1000",
    TECH: "科创50",
    SMALL + "+": "中证1000 · 追加",
    TECH + "+": "科创50 · 追加",
    GOLD: "华安黄金",
}
MAIN, ADD = "extra", "upper"
MIN_WAIT, MAX_WAIT = 3, 30
CAP, CEILING, HIGH = 0.15, 0.65, 0.60  # 一次追加、同基金目标上限、双持让仓门槛
LATE = -1_000_000.0  # 主仓优先，黄金最后


@dataclass(frozen=True)
class Leader(Replay):
    template: dict | None = None
    groups: dict | None = None
    raw_small: dict | None = None


def _equity(
    c: str, rows: list[dict], events: dict, score: dict, why: dict, factors: dict | None = None
) -> tuple[Asset, Asset]:
    seq = continuous(rows)
    p = [v["close"] for v in seq]
    ret = [y / x - 1 for x, y in zip(p, p[1:])]
    main = {}
    adds = {}
    orders = {}
    start = None
    live = armed = False
    for i in range(QUARTER, len(seq)):
        d = seq[i]["date"]
        f = feature(seq, ret, i)
        f = replace(f, capacity=min(MAX_TICKET, f.capacity))
        scale = (factors or {}).get(d, 1.0)
        main[d] = replace(f, weight=HALF * TERMS.slots * f.weight * scale)
        w = CAP * TERMS.slots
        if events.get(d) == BUY:
            start = i
            armed = True
        elif events.get(d) == SELL or (live and p[i] < min(p[i - MONTH : i])):
            if live:
                orders[d] = SELL
                why[c + "+", d] = "主仓退出" if events.get(d) == SELL else "追加跌破前20日最低收盘"
            start = None
            live = armed = False
        elif (
            armed
            and start is not None
            and MIN_WAIT <= i - start <= MAX_WAIT
            and p[i] > max(p[start], max(p[i - WEEK : i]))
        ):
            orders[d] = BUY
            live, armed = True, False
            q = HALF * (score[seq[start]["date"]] + score[d])
            w *= (HALF + q) * (factors or {}).get(seq[start]["date"], 1.0)
            why[c + "+", d] = f"超过入场信号收盘及前5日最高收盘，平均评分 {q:.3f}，主仓已成交并盈利才可追加"
        adds[d] = replace(f, weight=w, strength=LATE)
    bars = {v["date"]: v for v in rows}
    return Asset(c, bars, main, {MAIN: events}), Asset(c + "+", bars, adds, {ADD: orders})


def _groups(r: Replay, assets: dict, quality: dict) -> dict:
    groups = {}
    active: dict = {}
    start = ""
    for d in r.calendar:
        for c in PAIR:
            op = assets[c].events[MAIN].get(d)
            if op == BUY:
                active[c] = quality[c][d]
            if op == SELL:
                active.pop(c, None)
        if len(active) == len(PAIR) and fmean(active.values()) >= HIGH:
            start = start or d
            groups[d] = start
        else:
            start = ""
    return groups


def build(r: Replay, peers: dict) -> Leader:
    raw = r.assets[SMALL].events[r.pool[SMALL]]
    before = {d for d in r.calendar if d < r.tech_start}
    events = {
        SMALL: confirm(raw, before | recent_buys(r.raw_tech, r.calendar, WEEK)),
        TECH: r.assets[TECH].events[r.pool[TECH]],
    }
    rows = {c: list(r.assets[c].bars.values()) for c in PAIR}
    quality = scores({**peers, **rows})
    why = r.reasons.copy()
    assets = {}
    for c in PAIR:
        assets[c], assets[c + "+"] = _equity(c, rows[c], events[c], quality[c], why)
    g = r.assets[GOLD]
    assets[GOLD] = replace(
        g,
        events={MAIN: g.events[r.pool[GOLD]]},
        features={d: replace(f, weight=CAP * TERMS.slots, strength=2 * LATE) for d, f in g.features.items()},
    )
    pool = {c: ADD if c.endswith("+") else MAIN for c in assets}
    return Leader(
        **vars(replace(r, assets=assets, pool=pool, reasons=why)),
        template=assets,
        groups=_groups(r, assets, quality),
        raw_small=raw,
    )


def independent(r: Replay) -> Replay:
    if not isinstance(r, Leader) or not r.template:
        return r
    assets = {
        c: replace(a, features=a.features.copy(), events={k: v.copy() for k, v in a.events.items()})
        for c, a in r.template.items()
    }
    return replace(r, assets=assets, reasons={k: v for k, v in r.reasons.items() if k[0] != GOLD})


def _room(st: State, c: str) -> tuple[float, bool]:
    h = st.book.holdings[c]
    mv = float(h.close * h.units)
    cost = 0.0
    for t in reversed(st.book.trades):
        if t["code"] != c:
            continue
        if t["action"] == SELL:
            break
        cost += t["price"] * t["quantity"] + t["fee"]
    return max(0.0, CEILING - mv / float(st.book.value())), mv > cost


def _add(r: Leader, st: State, d: str, c: str) -> bool:
    a = r.assets[c]
    tag = c + "+"
    child = r.assets[tag]
    ev = child.events[ADD]
    h = st.book.holdings.get(c)
    if not h and tag in st.book.holdings and a.events[MAIN].get(d) == BUY:
        del a.events[MAIN][d]
    selling = h and (h.sell_signal or a.events[MAIN].get(d) == SELL)
    if selling and tag in st.book.holdings and h and d in child.features:
        f = child.features[d]
        child.features[d] = replace(f, capacity=max(0, f.capacity - h.units))
    if ev.get(d) != BUY:
        return False
    room, profit = _room(st, c) if h and not selling and c not in st.active else (0.0, False)
    if not room:
        del ev[d]
        return False
    f = child.features[d]
    child.features[d] = replace(f, weight=min(room * TERMS.slots, f.weight) if profit else 0.0)
    return profit and tag not in st.book.holdings and tag not in st.active


def prepare(r: Replay, st: State, d: str, released: set[str]) -> None:
    if not isinstance(r, Leader):
        return
    wants = [c for c in PAIR if _add(r, st, d, c)]
    group = (r.groups or {}).get(d)
    if not group:
        return
    orders = r.assets[GOLD].events[MAIN]
    if group in released:
        if orders.get(d) == BUY:
            del orders[d]
    elif wants and all(c in st.book.holdings for c in (*PAIR, GOLD)):
        orders[d] = SELL
        r.reasons[GOLD, d] = "双主仓已成交且评分达标，出现盈利追加申请，释放黄金，卖款下次排单才可用"
        released.add(group)
