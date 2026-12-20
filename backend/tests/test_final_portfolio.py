"""境内组合。用将来的买点、障碍成交、跨日未修复回撤和资金冲突检查。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.execution import simulate
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.account_risk import cash_limits, episodes, rolling, simultaneous_lows
from portfolio.analysis.focus.domestic.history import BOND, GOLD, RULE
from portfolio.analysis.focus.domestic.mandate import Policy, assemble, reserve_events, scale
from portfolio.analysis.focus.profiles import MONTH, NATIVE, Asset, Feature
from portfolio.analysis.focus.refine import BUY, SELL, SMALL, TECH

DAYS = [(date(2021, 1, 1) + timedelta(days=i)).isoformat() for i in range(250)]
PLAN = Policy(10, "plus", "b30")


def _asset(c: str, trend: bool = False) -> Asset:
    bars = {}
    for i, d in enumerate(DAYS):
        px = 1 + i / 100 if trend else 1
        quote = {"open": px, "close": px, "high": px + 0.01, "low": px - 0.01}
        bars[d] = {"date": d, "volume": 1000000, **quote, **{"check_" + k: v for k, v in quote.items()}}
    return Asset(c, bars, {d: Feature(1, 1000000, 0) for d in DAYS}, {NATIVE: {}})


def test_before_during_and_after_tech_warmup() -> None:
    a = _asset(SMALL)
    core = {SMALL: a}
    raw = {DAYS[5]: BUY}
    changed = scale(core, DAYS, DAYS[3], raw, 10)[SMALL]
    assert [changed.features[d].weight for d in DAYS[:11]] == [1, 1, 1, 0.5, 0.5, 1, 1, 1, 1, 1, 0.5]
    assert scale(core, DAYS, None, raw, 10) == core
    assert a.features[DAYS[3]].weight == 1
    assert scale(core, DAYS, DAYS[3], {}, 10)[SMALL].features[DAYS[4]] == changed.features[DAYS[4]]


def test_defensive_exit_is_causal_and_has_priority() -> None:
    events = [{DAYS[MONTH]: BUY, DAYS[MONTH + 1]: SELL}]
    actions = reserve_events(DAYS, events, True, 0)
    assert actions[DAYS[0]] == BUY and actions[DAYS[MONTH]] == SELL and actions[DAYS[2 * MONTH]] == BUY
    assert DAYS[MONTH + 1] not in actions
    assert reserve_events(DAYS, events, False, 0)[DAYS[MONTH]] == BUY
    with pytest.raises(ValueError):
        reserve_events(DAYS, events, True, -1)


def test_sizing_clips_cash_without_borrowing() -> None:
    core = {c: _asset(c) for c in (SMALL, TECH, "515080")}
    ds = DAYS[200:]
    for a in core.values():
        a.events[NATIVE][ds[2]] = BUY
    adds = {GOLD: _asset(GOLD, True), BOND: _asset(BOND)}
    assets, p = assemble(core, dict.fromkeys(core, NATIVE), adds, ds, PLAN)
    terms = Setup(initial=100000, slots=len(p))
    b = simulate(assets, ds, p, terms, 3)
    assert verify(b, assets, p, terms, 3) == len(ds)
    assert all(x["cash"] >= 0 and x["exposure"] <= 1 for x in b["ledger"])
    assert cash_limits(b, assets)
    assert b["trades"][0]["date"] == ds[1]
    assert not adds[GOLD].events.get(RULE)
    assert sum(t["code"] == GOLD for t in b["trades"]) == 1
    assert sum(t["code"] == BOND for t in b["trades"]) == 1


def test_weekly_observation_shift_and_no_peek() -> None:
    adds = {GOLD: _asset(GOLD, True), BOND: _asset(BOND)}
    ds = DAYS[200:]
    weekly = Policy(15, "week", "b10")
    a, _ = assemble({}, {}, adds, ds, weekly, offset=3)
    assert list(a[GOLD].events[RULE]) == ds[3::5]
    adds[GOLD].bars[ds[-1]]["close"] -= 0.005
    other, _ = assemble({}, {}, adds, ds, weekly, offset=3)
    assert other[GOLD].events == a[GOLD].events
    with pytest.raises(ValueError):
        Policy(25, "plain", "b10")


def test_calendar_drawdown_recovery_and_unfinished_path() -> None:
    first, last = episodes(DAYS[:7], [1, 1.1, 1.1, 0.88, 1, 1.1, 0.99])
    assert first["mdd"] == -20 and first["peak"] == DAYS[2]
    assert first["low"] == DAYS[3] and first["back"] == DAYS[5] and first["sessions"] == 3
    assert last["mdd"] == -10 and last["back"] is None
    assert episodes(DAYS[:2], [1, 1.1]) == []
    with pytest.raises(ValueError):
        episodes(DAYS[:3], [1, 1.2])
    r = rolling([1.0] * 244, DAYS[:244], 243)
    assert r["worst"] == 0 and r["positive"] == 0 and r["count"] == 1


def test_gap_changes_quantity_and_fill_without_rewriting_price() -> None:
    a = _asset(SMALL)
    ds = DAYS[:4]
    a.events[NATIVE][ds[0]] = BUY
    a.bars[ds[1]].update(open=1.075, check_open=1.075, high=1.08, check_high=1.08)
    pool = {SMALL: NATIVE}
    terms = Setup(slots=1, initial=100000)
    assets = {SMALL: a}
    b = simulate(assets, ds, pool, terms, 1)
    assert not b["trades"] and b["missed"][0]["limit"] == 1.05
    loose = Decimal("1.08")
    filled = simulate(assets, ds, pool, terms, 1, gap=loose)
    assert filled["trades"][0]["price"] == 1.075
    assert filled["trades"][0]["quantity"] < b["missed"][0]["quantity"]
    assert verify(filled, assets, pool, terms, 1, gap=loose) == len(ds)
    with pytest.raises(ArithmeticError):
        verify(filled, assets, pool, terms, 1)
    with pytest.raises(ValueError):
        simulate(assets, ds, pool, terms, 1, gap=Decimal("0.99"))
    stress = simultaneous_lows(filled, assets)
    assert stress["loss_pct"] < 100 * (min(filled["nav"]) - 1) and stress["date"] == ds[1]
