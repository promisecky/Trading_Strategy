"""场内基金历史与成交。用伪造的成交、错位分红及未来净值攻击回测。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from portfolio.analysis.focus.book import ONE, Setup
from portfolio.analysis.focus.continuous.execution import simulate
from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.history import BOND, GOLD, HALT, RESUME, RULE, US, _cross, _events, _price
from portfolio.analysis.focus.domestic.policy import TREND, Allocation, _signal, compose, deviation
from portfolio.analysis.focus.profiles import MONTH, Asset, Feature
from portfolio.analysis.focus.refine import BUY, SELL

TERMS = Setup(initial=100000, slots=1, capital_fraction=ONE)
START = date(2019, 1, 1)
DAYS = [(START + timedelta(days=i)).isoformat() for i in range(TREND + MONTH + 2)]
EVENT = {
    "ex": DAYS[2],
    "announced": DAYS[0],
    "registered": DAYS[1],
    "pay": DAYS[4],
    "dps": 0.5,
    "source": "https://example.org",
    "sha256": "0" * 64,
}


def _quote(d: str, price: float = 10.0) -> dict:
    prices = [price, price, price + 1, price - 1]
    return {"date": d, "q": [*prices, 100000], "s": [*prices, 10000000]}


def _asset(ds: list[str], code: str = GOLD) -> Asset:
    bars = {d: _price(code, _quote(d), False) for d in ds}
    return Asset(code, bars, {d: Feature(1, 100000, 0) for d in ds}, {RULE: {}})


@pytest.mark.parametrize("field", range(5))
def test_conflicting_quotes_fail_closed(field: int) -> None:
    q = _quote(DAYS[0])
    q["s"][field] += 100 if field == 4 else 0.01
    with pytest.raises(ValueError):
        _price(GOLD, q, False)


def test_disputed_close_keeps_both_sources() -> None:
    q = _quote("2018-08-17")
    q["s"][1] = 9.99
    assert _price(BOND, q, False)["close"] == 10
    b = _price(BOND, q, True)
    assert b["check_close"] == b["close"] == 9.99
    assert b["disputed"] == {"tencent": 10.0, "sina": 9.99}


def test_entitlement_receivable_then_cash() -> None:
    ds = DAYS[:6]
    a = _asset(ds, BOND)
    _events(a.bars, {"events": [EVENT]})
    a.events[RULE] = {ds[0]: BUY, ds[1]: SELL}
    book = simulate({BOND: a}, ds, {BOND: RULE}, TERMS, 1)
    assert verify(book, {BOND: a}, {BOND: RULE}, TERMS, 1) == len(ds)
    ledger = book["ledger"]
    amount = ledger[1]["units"][BOND] * EVENT["dps"]
    assert [r["receivable"] for r in ledger] == [0, 0, amount, amount, amount, 0]
    # 发放日仍记应收，下一交易日可用，不抢用未到资金。
    assert ledger[5]["cash"] == pytest.approx(ledger[4]["cash"] + amount)
    with pytest.raises(ValueError):
        _events(a.bars, {"events": [EVENT]})
    with pytest.raises(ValueError):
        _events(_asset(ds).bars, {"events": [dict(EVENT, registered=ds[0])]})


def test_missing_open_rejected_even_when_bar_exists() -> None:
    ds = DAYS[:6]
    a = _asset(ds)
    a.events[RULE] = {ds[0]: BUY, ds[1]: BUY, ds[2]: SELL}
    for i in (1, 3):
        a.bars[ds[i]]["no_open"] = True
    book = simulate({GOLD: a}, ds, {GOLD: RULE}, TERMS, 1)
    assert [t["date"] for t in book["missed"]] == [ds[1], ds[3]]
    assert [t["date"] for t in book["trades"]] == [ds[2], ds[4]]
    assert verify(book, {GOLD: a}, {GOLD: RULE}, TERMS, 1) == len(ds)
    a.bars[ds[2]]["no_open"] = True
    with pytest.raises(ArithmeticError):
        verify(book, {GOLD: a}, {GOLD: RULE}, TERMS, 1)


def test_nav_split_no_peek_and_warning() -> None:
    dates = ["2022-03-24", "2022-03-25", "2022-03-28", RESUME, "2022-03-31"]
    a = _asset(dates, US)
    f: dict = {
        "nav": {dates[0]: 20, dates[1]: 30, RESUME: 100},
        "warnings": [(dates[2], "x", True)],
        "split": {"closed": HALT, "new": RESUME, "ratio": 2},
    }
    _cross(a.bars, f)
    assert a.bars[dates[2]]["no_open"] and a.bars[RESUME]["split"] == 2
    assert deviation(f, dates, 2, 10, 3)["gap"] is None
    v = deviation(f, dates, 3, 10, 3)
    assert v["nav_date"] == dates[0] and v["gap"] == 0 and v["warning"]
    assert not _signal(a, f, RESUME, Allocation(US, 10))[0]
    f["warnings"].clear()
    assert _signal(a, f, RESUME, Allocation(US, 10))[0] == {RESUME: BUY}
    f["nav"][RESUME] = 0.001
    assert _signal(a, f, RESUME, Allocation(US, 10))[0] == {RESUME: BUY}
    f["nav"][dates[0]] = 18
    assert not _signal(a, f, RESUME, Allocation(US, 10))[0]
    assert deviation({"nav": {DAYS[0]: 10}, "warnings": []}, DAYS, MONTH, 10, 3)["gap"] is None


def test_budget_no_repeated_buy_and_invalid_inputs() -> None:
    a = _asset(DAYS)
    g = Allocation(GOLD, 10)
    f: dict = {"funds": {GOLD: {}}}
    for extras in ((g, g), (g, Allocation(BOND, 20))):
        with pytest.raises(ValueError):
            compose({}, {}, {GOLD: a}, f, DAYS[0], extras)
    assets, pool, _ = compose({}, {}, {GOLD: a}, f, DAYS[0], (g,))
    b = simulate(assets, DAYS, pool, TERMS, 1)
    assert len(b["trades"]) == 1
    assert b["trades"][0]["quantity"] == 900
    assert not a.events[RULE] and a.features[DAYS[0]].weight == 1
    for code in ("SPY", "GC001", "Au99.99"):
        with pytest.raises(ValueError):
            Allocation(code, 10)
    with pytest.raises(ValueError):
        Allocation(US, 10, lag=1)
    with pytest.raises(ValueError):
        Allocation(GOLD, 10, TREND, band=float("nan"))


def test_ma_warmup_hysteresis_and_prefix() -> None:
    a = _asset(DAYS)
    d = DAYS[TREND - 1]
    a.bars[DAYS[TREND - 2]] = _price(GOLD, _quote(DAYS[TREND - 2], 9), False)
    p = Allocation(GOLD, 10, TREND)
    assert d not in _signal(a, {}, DAYS[TREND - 2], p)[0]
    assert _signal(a, {}, d, p)[0][d] == BUY
    buffered = Allocation(GOLD, 10, TREND, band=1)
    assert d not in _signal(a, {}, d, buffered)[0]
    a.bars[DAYS[-3]] = _price(GOLD, _quote(DAYS[-3], 8), False)
    assert _signal(a, {}, d, p)[0] == {d: BUY, DAYS[-3]: SELL}
    assert _signal(a, {}, d, buffered)[0] == {DAYS[-3]: SELL}
    shifted = Allocation(GOLD, 10, TREND, offset=1)
    assert _signal(a, {}, DAYS[TREND - 2], shifted)[0][d] == BUY
