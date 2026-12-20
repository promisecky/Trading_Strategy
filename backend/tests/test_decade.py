"""三品种入场、退出、动态预算的边界及未来信息攻击。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal

import pytest

from portfolio.analysis.focus.audit import audit
from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.engine import run_book
from portfolio.analysis.focus.profiles import NATIVE, Asset, Feature
from portfolio.analysis.focus.refine import (
    BUY,
    DIVERSIFY,
    INCOME,
    MUTUAL,
    SELL,
    SMALL,
    TECH,
    Design,
    adjust,
    confirm,
    guard,
    recent_buys,
)

DATES = [(date(2023, 1, 1) + timedelta(days=i)).isoformat() for i in range(40)]


def _asset(code: str, events: dict[int, str], prices: dict[int, float] | None = None) -> Asset:
    bars = {}
    for i, d in enumerate(DATES):
        value = (prices or {}).get(i, 1.0)
        bars[d] = {
            "date": d,
            "open": value,
            "high": value + 0.01,
            "low": value - 0.01,
            "close": value,
            "volume": 10000,
            "check_open": value,
            "check_high": value + 0.01,
            "check_low": value - 0.01,
            "check_close": value,
        }
    features = {d: Feature(1.0, 1000000, 0) for d in DATES}
    return Asset(code, bars, features, {NATIVE: {DATES[i]: side for i, side in events.items()}})


def test_boundaries_use_calendar_and_include_signal_day_only_once() -> None:
    events = {DATES[3]: BUY, DATES[5]: SELL}
    assert recent_buys(events, DATES, 1) == {DATES[3]}
    assert recent_buys(events, DATES, 10) == set(DATES[3:13])
    with pytest.raises(ValueError):
        recent_buys(events, DATES[::-1], 1)
    with pytest.raises(ValueError):
        recent_buys(events, DATES, 0)
    with pytest.raises(ValueError):
        Design(budget="invalid")


def test_cancelled_buy_cannot_return_or_leave_orphan_sell() -> None:
    events = {DATES[1]: BUY, DATES[9]: SELL, DATES[15]: BUY, DATES[17]: SELL}
    allowed = {DATES[2], DATES[9], DATES[15]}
    assert confirm(events, allowed) == {DATES[15]: BUY, DATES[17]: SELL}


def test_recovery_needs_live_original_signal_and_new_high() -> None:
    a = _asset(SMALL, {0: BUY, 25: SELL}, {19: 0.93, 20: 0.90, 22: 1.02, 25: 1.10, 26: 1.11})
    expected = {DATES[0]: BUY, DATES[20]: SELL}
    assert guard(a, 20, False) == expected
    assert guard(a, 20, True) == {**expected, DATES[22]: BUY, DATES[25]: SELL}
    assert guard(a, 0, True) == a.events[NATIVE]
    a.events[NATIVE] = {DATES[0]: BUY, DATES[22]: SELL}
    assert guard(a, 20, True) == expected


def test_dividend_is_not_a_price_break() -> None:
    a = _asset(SMALL, {0: BUY, 25: SELL}, {i: 0.9 for i in range(20, 40)})
    a.bars[DATES[20]].update(dps=0.1, pay_date=DATES[21])
    assert guard(a, 20, True) == a.events[NATIVE]


def test_later_confirmation_cannot_increase_existing_position() -> None:
    sm = _asset(SMALL, {1: BUY, 15: SELL})
    tech = _asset(TECH, {3: BUY, 18: SELL})
    red = _asset(INCOME, {3: BUY, 10: SELL})
    assets = {a.code: a for a in (sm, tech, red)}
    before = deepcopy(assets)
    tuned = adjust(assets, DATES, Design(breadth=10, budget=MUTUAL))
    assert before == assets
    assert tuned[SMALL].features[DATES[1]].weight == pytest.approx(2 / 3)
    assert tuned[TECH].features[DATES[3]].weight == 1
    assert tuned[INCOME].features[DATES[3]].weight == pytest.approx(2 / 3)
    plan = {"2023": dict.fromkeys(tuned, NATIVE)}
    setup = Setup(initial=100000, capital_fraction=Decimal("0.9"))
    book = run_book(tuned, DATES, plan, setup)
    assert audit(book, tuned, plan, setup) == len(DATES)
    units = book["ledger"][4]["units"]
    assert units[TECH] > units[SMALL] == book["ledger"][2]["units"][SMALL]
    assert units[INCOME] == units[SMALL]
    alt = adjust(assets, DATES, Design(budget=DIVERSIFY))
    assert alt[TECH].features[DATES[3]].weight == pytest.approx(2 / 3)
    assert alt[SMALL].features[DATES[1]].weight == 1


def test_future_signals_and_crash_cannot_change_prior_trades() -> None:
    spec = Design(10, 20, budget=MUTUAL)
    assets = {c: _asset(c, {1: BUY, 23: SELL}) for c in (SMALL, TECH, INCOME)}
    plan = {"2023": dict.fromkeys(assets, NATIVE)}
    setup = Setup(capital_fraction=Decimal("0.9"))
    prior = run_book(adjust(assets, DATES, spec), DATES[:22], plan, setup)
    assets[SMALL] = _asset(SMALL, {1: BUY, 35: SELL}, {22: 0.8, 23: 0.2})
    assets[TECH].events[NATIVE][DATES[26]] = BUY
    after = run_book(adjust(assets, DATES, spec), DATES, plan, setup)
    assert prior["ledger"] == after["ledger"][:22]
    assert prior["trades"] == [t for t in after["trades"] if t["date"] < DATES[22]]
