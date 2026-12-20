"""时序、到期交收、最低费用、双源冲突及资金守恒反例。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.continuous.arrival import deliveries, postpone
from portfolio.analysis.focus.continuous.execution import simulate
from portfolio.analysis.focus.continuous.sweep import Funding, Sweep, interest, overlay, quotes
from portfolio.analysis.focus.continuous.sweep_audit import audit_sweep
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.profiles import NATIVE, Asset, Feature
from portfolio.analysis.focus.refine import BUY, SELL, SMALL, TECH

DATES = ["2017-05-25", "2017-05-26", "2017-05-31", "2017-06-01", "2017-06-02"]
SETUP = Setup(initial=310_000)
POOL = {TECH: NATIVE}


def _source(dates: list[str]) -> dict:
    prices = [3.5, 3.65, 3.9, 3.0]
    return {
        "symbol": "204001",
        "columns": ["open", "close", "high", "low"],
        "rates": [{"date": d, "sina": prices.copy(), "tencent": prices.copy()} for d in dates],
    }


def _asset(c: str, dates: list[str], events: dict[str, str], capacity: int = 15000) -> Asset:
    price = {"open": 1.0, "high": 1.01, "low": 0.99, "close": 1.0}
    data = {**price, **{"check_" + k: v for k, v in price.items()}, "volume": 10000}
    return Asset(
        c, {d: dict(data, date=d) for d in dates}, {d: Feature(1, capacity, 1) for d in dates}, {NATIVE: events}
    )


def _flat(dates: list[str]) -> dict:
    return simulate({}, dates, {}, SETUP, 1)


def test_holiday_is_measured_from_settlement() -> None:
    assert interest(100000, 3.65, DATES[1], DATES[2]) == 50
    b = _flat(DATES)
    source = _source(DATES)
    v = overlay(b, quotes(source, DATES), SETUP.initial, Sweep())
    assert [row["paid"] for row in v["rows"]] == [0, 0, 150, 30, 30]
    assert v["rows"][-1]["net"] == 195
    assert audit_sweep(b, source, SETUP.initial, Sweep(), v) == len(DATES)


@pytest.mark.parametrize("anomaly", ["missing", "conflict"])
def test_after_the_fact_quote_quality_never_changes_order_size(anomaly: str) -> None:
    b = _flat(DATES)
    source = _source(DATES)
    source["rates"][0]["tencent"] = None if anomaly == "missing" else [3.5, 3.6, 3.9, 3.0]
    v = overlay(b, quotes(source, DATES), SETUP.initial, Sweep())
    assert v["rows"][0]["status"] == anomaly
    assert v["rows"][0]["principal"] == 300000
    assert v["rows"][0]["fee"] == 3 and v["rows"][2]["paid"] == 0
    audit_sweep(b, source, SETUP.initial, Sweep(), v)


def test_no_anticipation_and_no_old_regime_income() -> None:
    ds = ["2017-05-19", "2017-05-22", *DATES]
    a = _flat(ds)
    short = overlay(_flat(ds[:4]), quotes(_source(ds[:4]), ds[:4]), SETUP.initial, Sweep())
    long = overlay(a, quotes(_source(ds), ds), SETUP.initial, Sweep())
    assert short["rows"] == long["rows"][:4]
    assert short["rows"][0]["principal"] == 0
    assert short["rows"][1]["principal"] == 300000


@pytest.mark.parametrize("error", ["date", "symbol", "quote", "nan"])
def test_invalid_rates_rejected(error: str) -> None:
    s = _source(DATES)
    if error == "date":
        s["rates"][1]["date"] = DATES[0]
    elif error == "symbol":
        s["symbol"] = "204007"
    else:
        s["rates"][1]["sina"][2] = 1 if error == "quote" else float("nan")
    with pytest.raises(ValueError):
        quotes(s, DATES)


@pytest.mark.parametrize("field", ["fee", "paid", "principal", "net", "rate", "free"])
def test_corrupt_cash_ledger_rejected(field: str) -> None:
    b = _flat(DATES)
    s = _source(DATES)
    layer = overlay(b, quotes(s, DATES), SETUP.initial, Sweep())
    layer["rows"][2][field] += 1
    with pytest.raises(ArithmeticError):
        audit_sweep(b, s, SETUP.initial, Sweep(), layer)


def test_no_reuse_of_sales_and_guarded_settlement() -> None:
    a = {TECH: _asset(TECH, DATES, {DATES[0]: BUY, DATES[1]: SELL}, 100_000)}
    s = _source(DATES)
    setup = Setup(initial=1_000_000)
    for guard in (False, True):
        plan = Funding(quotes(s, DATES), Sweep(), guard)
        b = simulate(a, DATES, POOL, setup, 3, funding=plan)
        verify(b, a, POOL, setup, 3, guarded=guard)
        audit_sweep(b, s, setup.initial, plan.spec, {**b, "rows": b["sweep"]}, guarded=guard)
        assert [t["action"] for t in b["trades"]] == [BUY, SELL]
        if guard:
            assert b["sweep"][0]["principal"] == 100_000
            assert b["sweep"][1]["principal"] == 0
        else:
            assert b["sweep"][2]["free"] == b["ledger"][1]["cash"]


def test_renewal_fee_floor_preserves_first_order() -> None:
    a = {TECH: _asset(TECH, DATES, {DATES[0]: BUY}, 9000)}
    base = simulate(a, DATES, POOL, SETUP, 3)
    new = simulate(a, DATES, POOL, SETUP, 3, economical=True)
    assert base["trades"][:1] == new["trades"] and len(base["trades"]) == 3
    with pytest.raises(ArithmeticError):
        verify(base, a, POOL, SETUP, 3, economical=True)
    verify(new, a, POOL, SETUP, 3, economical=True)


def test_waiting_for_missing_day_cannot_create_phantom_round_trip() -> None:
    a = {SMALL: _asset(SMALL, DATES, {DATES[0]: BUY, DATES[1]: SELL}), TECH: _asset(TECH, DATES, {})}
    after, source = postpone(a, DATES, {DATES[0]: 2})
    assert after[SMALL].events[NATIVE] == source[SMALL] == {}
    assert deliveries(DATES, {DATES[0]: 2})[DATES[1]] == DATES[2]
    assert DATES[-1] not in deliveries(DATES, {DATES[-1]: 1})
    with pytest.raises(ValueError):
        deliveries(DATES, {DATES[0]: -1})


def test_delayed_repricing_respects_original_breadth() -> None:
    ds = [(date(2020, 1, 1) + timedelta(days=i)).isoformat() for i in range(65)]
    a = {SMALL: _asset(SMALL, ds, {ds[60]: BUY}), TECH: _asset(TECH, ds, {})}
    a[SMALL].features[ds[60]] = Feature(2 / 3, 100, 0)
    a[SMALL].features[ds[61]] = Feature(1, 200, 0)
    after, origins = postpone(a, ds, {ds[60]: 1})
    f = after[SMALL].features[ds[61]]
    assert origins[SMALL][ds[61]] == ds[60]
    assert f.weight == pytest.approx(2 / 3) and f.capacity == 200
    assert a[SMALL].features[ds[61]].weight == 1
    assert after[SMALL].events[NATIVE] == {ds[61]: BUY}


def test_principal_plus_fees_must_fit() -> None:
    b = simulate({}, DATES, {}, Setup(initial=100_000), 1)
    out = overlay(b, quotes(_source(DATES), DATES), 100_000, Sweep())
    assert not any(row["principal"] for row in out["rows"])
    with pytest.raises(ValueError):
        Sweep(fraction=Decimal("1.01"))
