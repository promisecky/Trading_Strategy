"""R32-I。2022-10-10 的中证深底接近阈值，同日科创可使用部分证据。
2024-01-22 的观察未结束时禁止 01-30 重复入场。组合许可与市场观察分开。
国债每 20 日检查，获批宽基优先。实收卖款的后续补买在成交层处理。
"""

from __future__ import annotations

from dataclasses import replace

from base.analysis.strategy import zz_params as limits
from base.analysis.strategy.kc50 import evaluate_kc50
from base.analysis.strategy.zz_helpers import _dd_from_high, _recent_accum
from base.analysis.strategy.zz_position import SmallPosition
from portfolio.analysis.focus.domestic.history import BOND, GOLD
from portfolio.analysis.focus.profiles import Asset
from portfolio.analysis.focus.refine import BUY, SELL, SMALL, TECH, recent_buys
from portfolio.v10.analysis.leader import ADD, CAP, LATE, MAIN, PAIR, Leader, _equity, _groups
from portfolio.v10.analysis.model import TERMS, Replay
from portfolio.v10.analysis.quality import MONTH, WEEK, scores

VERSION = "R32-I"
YEARS = 250  # 以此前一交易年衡量跌幅的稀有程度
EXTREME = 0.01
BAND = 0.10  # 仅在原门槛最后一成内线性过渡
FLOOR = 1e-9
CONFIRM = 2 * WEEK
DEFENSE = 0.30  # 沿用 V10 国债预算，保留现金等待宽基
BOND_PRIORITY = 3 * LATE


class Candidate(Leader):
    """独立版本标识，保留跟投策略日历。"""


def panic_days(rows: list[dict]) -> set[str]:
    changes = [v.get("change_pct") for v in rows]
    days = set()
    for i in range(YEARS, len(rows)):
        x = changes[i]
        window = changes[i - YEARS : i]
        if x is not None and x < 0 and None not in window and sum(v <= x for v in window) <= YEARS * EXTREME:
            days.add(rows[i]["date"])
    return days


def weight(ratio: float) -> float:
    return min(1.0, max(0.0, (ratio - 1 + BAND) / BAND))


def evidence(rows: list[dict], closes: list[float], i: int) -> tuple[float, str]:
    v = rows[i]
    pp, mp = v.get("price_position"), v.get("_mp")
    chg = v.get("change_pct")
    if pp is None or chg is None:
        return 0.0, ""
    values: dict[str, float] = {}
    if pp <= limits.PANIC_PP_MAX:
        values["恐慌底"] = -chg / limits.PANIC_CHG_MIN
    if not _recent_accum(rows, i, limits.QUIET_NO_ACCUM_DAYS):
        if pp <= limits.QUIET_PP_MAX and mp is not None and mp <= limits.QUIET_MARGIN_MAX:
            values["缩量深底"] = -_dd_from_high(closes, i, YEARS) / limits.QUIET_DD_MIN
        if pp <= limits.RAPID_PP_MAX:
            values["急跌末端"] = min(
                -chg / limits.RAPID_CHG_MIN, -_dd_from_high(closes, i, MONTH) / limits.RAPID_DD20_MIN
            )
    path = max(values, key=lambda k: values[k], default="")
    return weight(values.get(path, 0.0)), path


def _small(r: Replay, raw: dict, observed: dict, marks: dict, why: dict) -> tuple[dict, dict]:
    rows = (r.observations or {})[SMALL]
    closes = [v["close_price"] for v in rows]
    good = recent_buys(dict.fromkeys(observed, BUY), r.calendar, WEEK)
    events: dict = {}
    factors: dict = {}
    watching = active = False
    extra: SmallPosition | None = None
    for i, t in enumerate(rows):
        d = t["date"]
        op = raw.get(d)
        prior = watching
        if op in (BUY, SELL):
            watching = op == BUY
        if extra:
            reason = extra.exit(rows, closes, i)
            if reason:
                events[d] = SELL
                why[SMALL, d] = reason
                extra = None
        elif active:
            if op == SELL:
                events[d] = SELL
                active = False
        elif op == BUY and (d < r.tech_start or d in good):
            events[d] = BUY
            factors[d] = 1.0
            active = True
            why[SMALL, d] = r.reasons[SMALL, d] + (
                " · 近5日科创独立观察确认" if d >= r.tech_start else " · 科创预热前独立入场"
            )
        elif not prior and op != SELL and d in marks and d in observed:
            factors[d], path = marks[d]
            events[d] = BUY
            extra = SmallPosition.open(rows, i, path)
            why[SMALL, d] = f"{path} · 科创同日确认，采用原预算 {factors[d]:.1%}"
    return events, factors


def signals(r: Replay, why: dict) -> tuple[dict, dict, dict, dict]:
    rows = (r.observations or {})[SMALL]
    tech = (r.observations or {})[TECH]
    closes = [v["close_price"] for v in rows]
    raw = r.assets[SMALL].events[r.pool[SMALL]]
    marks = {
        v["date"]: mark
        for i, v in enumerate(rows)
        if v["date"] >= r.tech_start and (mark := evidence(rows, closes, i))[0] > FLOOR
    }
    full = recent_buys(raw, r.calendar, CONFIRM)
    result, observed = evaluate_kc50(tech, panic_days(tech), full | set(marks))
    events: dict = {TECH: {}}
    factors: dict = {TECH: {}}
    for t in result["trades"]:
        d = t["date"]
        events[TECH][d] = t["action"]
        why[TECH, d] = t["reason"]
        if t["action"] == BUY:
            q, path = (1.0, "近10日中证原始信号") if d in full else marks[d]
            factors[TECH][d] = q
            why[TECH, d] += f" · 中证{path}确认，采用原预算 {q:.1%}"
    events[SMALL], factors[SMALL] = _small(r, raw, observed, marks, why)
    return events, factors, raw, dict.fromkeys(observed, BUY)


def _defense(r: Replay, events: dict, why: dict) -> Asset:
    a = r.assets[BOND]
    fs = a.features.copy()
    orders = {}
    active: set[str] = set()
    armed = False
    for i, d in enumerate(r.calendar):
        for c in PAIR:
            op = events[c].get(d)
            if op == BUY:
                active.add(c)
            elif op == SELL:
                active.discard(c)
        if active and armed:
            orders[d] = SELL
            why[BOND, d] = "宽基主仓已获准，释放国债。实际卖款从后续排单起可用"
            armed = False
        elif not active and not armed and i % MONTH == 0:
            orders[d] = BUY
            fs[d] = replace(fs[d], weight=DEFENSE * TERMS.slots, strength=BOND_PRIORITY)
            why[BOND, d] = "20 日检查日无有效宽基主仓许可，国债预算上限 30%"
            armed = True
    return replace(a, features=fs, events={MAIN: orders})


def build_candidate(r: Replay, peers: dict) -> Candidate:
    why = r.reasons.copy()
    events, factors, raw, observed = signals(r, why)
    rows = {c: list(r.assets[c].bars.values()) for c in PAIR}
    quality = scores({**peers, **rows})
    assets = {}
    details = r.evidence.copy()
    for c in PAIR:
        assets[c], assets[c + "+"] = _equity(c, rows[c], events[c], quality[c], why, factors[c])
        for t in (r.observations or {})[c]:
            d = t["date"]
            if d in events[c]:
                details[c, d] = {
                    k: t.get(k) for k in ("price_position", "volume_ratio", "share_prob", "shares_delta_yi")
                }
    gold = r.assets[GOLD]
    assets[GOLD] = replace(
        gold,
        events={MAIN: gold.events[r.pool[GOLD]]},
        features={d: replace(f, weight=CAP * TERMS.slots, strength=2 * LATE) for d, f in gold.features.items()},
    )
    assets[BOND] = _defense(r, events, why)
    pool = {c: ADD if c.endswith("+") else MAIN for c in assets}
    core = replace(r, assets=assets, pool=pool, reasons=why, evidence=details, raw_tech=observed)
    return Candidate(**vars(core), template=assets, groups=_groups(r, assets, quality), raw_small=raw)
