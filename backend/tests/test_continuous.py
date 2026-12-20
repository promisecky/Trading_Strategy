"""账户不得重置，短周期交接无前视，成交复核必须对损坏的账本报错。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.attribution import attribute, cycles
from portfolio.analysis.focus.continuous.execution import simulate
from portfolio.analysis.focus.continuous.launch import BREAK, MATURE_BARS, Model, idle_dates, ready, supplement
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.profiles import NATIVE, QUARTER, Asset, Feature
from portfolio.analysis.focus.refine import BUY, SELL, SMALL, TECH

TERMS = Setup(initial=10000)
POOL = {TECH: NATIVE}
MODEL = Model(BREAK, QUARTER)


def _bar(d: str, price: float) -> dict:
    quotes = {"open": price, "high": price + 0.01, "low": price - 0.01, "close": price}
    return {"date": d, "volume": 100.0, **quotes, **{"check_" + k: x for k, x in quotes.items()}}


def _sample(n: int = 10) -> tuple[Asset, list[str]]:
    dates = [(date(2020, 12, 29) + timedelta(days=i)).isoformat() for i in range(n)]
    a = Asset(TECH, {d: _bar(d, 1) for d in dates}, {d: Feature(1, 100, 1) for d in dates}, {NATIVE: {dates[0]: BUY}})
    return a, dates


def _book(a: Asset, dates: list[str], n: int = 3) -> dict:
    result = simulate({TECH: a}, dates, POOL, TERMS, n)
    assert verify(result, {TECH: a}, POOL, TERMS, n) == len(dates)
    return result


def test_warmup_requires_both_lagged_shares_and_slopes() -> None:
    rows = [{"date": str(i), "shares_delta_yi": 1} for i in range(MATURE_BARS - 1)]
    assert ready(rows) is None
    assert ready([*rows, {"date": "x", "shares_delta_yi": None}]) is None
    assert ready([*rows, {"date": "x", "shares_delta_yi": 0}]) == "x"


def test_handoff_at_close_never_liquidates_a_day_early() -> None:
    a, ds = _sample(66)
    a.events[NATIVE] = {}
    for d in ds[60:]:
        a.bars[d] = _bar(d, 1.02)
    order = supplement(a, NATIVE, MODEL, ds[63])
    assert order.events[NATIVE] == {ds[60]: BUY, ds[63]: SELL}
    b = _book(order, ds, 1)
    assert [x["date"] for x in b["trades"]] == [ds[61], ds[64]]
    part = Asset(TECH, {d: a.bars[d] for d in ds[:63]}, a.features, a.events)
    old = _book(supplement(part, NATIVE, MODEL), ds[:63], 1)
    assert old["ledger"] == b["ledger"][:63]
    assert not old["pending"] and not a.events[NATIVE]


def test_handoff_preserves_primary_signal_and_no_rebuy() -> None:
    a, ds = _sample(68)
    a.events[NATIVE] = {ds[62]: BUY, ds[64]: SELL}
    for d in ds[60:]:
        a.bars[d] = _bar(d, 1.02)
    merged = supplement(a, NATIVE, MODEL, ds[62])
    b = _book(merged, ds, 1)
    assert [x["date"] for x in b["trades"]] == [ds[61], ds[65]]


def test_capacity_both_sides_and_round_spans_year() -> None:
    a, ds = _sample()
    a.events[NATIVE][ds[3]] = SELL
    b = _book(a, ds)
    assert [t["quantity"] for t in b["trades"]] == [100] * 6
    assert [r["units"].get(TECH, 0) for r in b["ledger"]] == [0, 100, 200, 300, 200, 100, 0, 0, 0, 0]
    daily = attribute(b, {TECH: a}, TERMS.initial)
    (row,) = cycles(b, {TECH: a}, daily)
    assert row["profit"] == -30 and row["cost"] == 315
    assert row["entry"] == ds[1] and row["exit"] == ds[6]


def test_sell_cancels_continuation_and_retries_after_halt() -> None:
    a, ds = _sample()
    a.events[NATIVE][ds[1]] = SELL
    del a.bars[ds[2]], a.features[ds[2]]
    b = _book(a, ds)
    assert [t["date"] for t in b["trades"]] == [ds[1], ds[4]]
    assert b["missed"][0]["date"] == ds[2]
    assert attribute(b, {TECH: a}, TERMS.initial)[2]["pnl"][TECH] == 0


def test_original_limit_blocks_chasing_and_cancels_remainder() -> None:
    a, ds = _sample()
    a.bars[ds[1]] = _bar(ds[1], 1.04)
    a.bars[ds[2]] = _bar(ds[2], 1.06)
    b = _book(a, ds)
    assert b["missed"][0]["limit"] == 1.05
    assert len(b["trades"]) == 1 and b["ledger"][-1]["units"][TECH] == 100


def test_sell_at_ex_date_earns_coupon_once() -> None:
    a, ds = _sample()
    a.events[NATIVE][ds[1]] = SELL
    a.bars[ds[2]] = dict(_bar(ds[2], 0.9), dps=0.1, pay_date=ds[4])
    b = _book(a, ds)
    assert b["ledger"][4]["receivable"] == 10
    assert b["ledger"][5]["receivable"] == 0
    daily = attribute(b, {TECH: a}, TERMS.initial)
    assert sum(r["pnl"][TECH] for r in daily) == pytest.approx(-10)


def test_split_cancels_unadjusted_buy_and_rounds_holding() -> None:
    a, ds = _sample()
    a.bars[ds[2]] = dict(_bar(ds[2], 3), split=0.335, rounding="ceil")
    b = _book(a, ds)
    assert len(b["missed"]) == 1 and b["ledger"][-1]["units"][TECH] == 34
    assert attribute(b, {TECH: a}, TERMS.initial)[2]["pnl"][TECH] == 2


def test_never_spend_expected_sale_proceeds() -> None:
    a, ds = _sample()
    other, _ = _sample()
    other.code = SMALL
    other.events[NATIVE] = {ds[1]: BUY}
    a.events[NATIVE][ds[1]] = SELL
    a.features[ds[0]] = Feature(1, 10000, 1)
    a.features[ds[1]] = Feature(1, 10000, 1)
    a.bars[ds[1]].update(close=2, check_close=2, high=2, check_high=2)
    other.features[ds[1]] = Feature(1, 10000, 1)
    setup = Setup(slots=2, initial=1000)
    assets = {TECH: a, SMALL: other}
    pool = dict.fromkeys(assets, NATIVE)
    b = simulate(assets, ds, pool, setup, 1)
    verify(b, assets, pool, setup, 1)
    assert b["trades"][-1]["quantity"] == 500
    assert b["attempts"][-1]["budget"] == 595


@pytest.mark.parametrize("field", ["fee", "limit", "price", "quantity", "cash", "quote", "sequence"])
def test_tampering_detected(field: str) -> None:
    a, ds = _sample()
    b = _book(a, ds)
    b["trades"][1][field] = ds[0] if field == "quote" else 7
    with pytest.raises(ArithmeticError):
        verify(b, {TECH: a}, POOL, TERMS, 3)


def test_cross_check_rejects_corrupt_mark_and_nav() -> None:
    a, ds = _sample()
    b = _book(a, ds)
    a.bars[ds[3]]["check_close"] = 1.01
    with pytest.raises(ArithmeticError):
        verify(b, {TECH: a}, POOL, TERMS, 3)
    b["ledger"][4]["value"] += 1
    with pytest.raises(ArithmeticError):
        attribute(b, {TECH: a}, TERMS.initial)


def test_other_primary_takes_priority_until_it_exits() -> None:
    a, ds = _sample(68)
    a.events[NATIVE] = {}
    other = {ds[61]: BUY, ds[63]: SELL}
    idle = idle_dates([a.events[NATIVE], other], ds)
    for i, d in enumerate(ds[60:]):
        a.bars[d] = _bar(d, 1.02 + i * 0.02)
    extra = supplement(a, NATIVE, MODEL, idle=idle)
    assert extra.events[NATIVE] == {ds[60]: BUY, ds[61]: SELL, ds[63]: BUY}
    assert ds[62] not in idle and ds[63] in idle
