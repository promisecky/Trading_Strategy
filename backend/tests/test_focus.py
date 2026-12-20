"""共用资金、信号时序、开盘保护、停牌、份额折算及流水篡改的反例。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta

import pytest

from portfolio.analysis.focus.audit import audit
from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.engine import run_book
from portfolio.analysis.focus.profiles import FAST, Asset, Feature, build_asset

DAYS = [f"2024-04-0{i}" for i in range(1, 7)]
ONE = Setup(slots=1, initial=1000)


def _asset(code: str, strength: float = 1.0, start: int = 0) -> Asset:
    bars = {
        d: {
            "date": d,
            "open": 1.0,
            "high": 1.01,
            "low": 0.99,
            "close": 1.0,
            "check_open": 1.0,
            "check_high": 1.01,
            "check_low": 0.99,
            "check_close": 1.0,
        }
        for d in DAYS
    }
    features = {d: Feature(1, 10000, strength) for d in DAYS}
    return Asset(code, bars, features, {FAST: {DAYS[start]: "BUY", DAYS[start + 1]: "SELL"}})


def _run(assets: dict[str, Asset], setup: Setup = ONE) -> dict:
    plan = {"2024": dict.fromkeys(assets, FAST)}
    out = run_book(assets, DAYS, plan, setup)
    assert audit(out, assets, plan, setup) == len(DAYS)
    return out


def test_cash_not_reused_in_same_open_and_gap_cannot_enlarge_quantity() -> None:
    a, b = _asset("510300"), _asset("512100", start=1)
    a.bars[DAYS[1]].update(open=0.9, check_open=0.9, low=0.9, check_low=0.9)
    book = _run({x.code: x for x in (a, b)})
    assert [(t["code"], t["quantity"]) for t in book["trades"]] == [("510300", 900)] * 2
    assert book["ledger"][-1]["cash"] == 1080
    assert book["trades"][0]["signal"] == DAYS[0] and book["trades"][0]["date"] == DAYS[1]


def test_duplicate_index_not_bought_twice_and_strongest_gets_slot() -> None:
    assets = {c: _asset(c, i) for i, c in enumerate(("510050", "510300", "588000", "588200", "515080", "512400"))}
    out = _run(assets, Setup())
    assert set(out["ledger"][1]["units"]) == {"512400", "515080", "588200"}


def test_gap_and_one_price_cancel_entries() -> None:
    asset = _asset("510500")
    b = asset.bars[DAYS[1]]
    b.update(open=1.06, high=1.06, check_open=1.06, check_high=1.06)
    assert not _run({asset.code: asset})["trades"]
    b.update(open=1, high=1, low=1, check_open=1, check_high=1, check_low=1)
    assert len(_run({asset.code: asset})["missed"]) == 1


def test_halt_carries_mark_and_retries_sell_after_rounding_split() -> None:
    a = _asset("512100")
    del a.bars[DAYS[2]]
    a.bars[DAYS[3]].update(split=0.36555, rounding="ceil")
    out = _run({a.code: a})
    assert [t["quantity"] for t in out["trades"]] == [900, 329]
    assert out["trades"][-1]["date"] == DAYS[3]
    assert out["ledger"][2]["value"] == 995
    del a.bars[DAYS[3]]["rounding"]
    with pytest.raises(ValueError, match="取整"):
        _run({a.code: a})


def test_seller_keeps_unpaid_coupon_and_does_not_reuse_cash() -> None:
    a = _asset("515080")
    a.bars[DAYS[2]].update(dps=0.1, pay_date=DAYS[4], open=0.9, check_open=0.9, low=0.9, check_low=0.9)
    out = _run({a.code: a})
    assert out["ledger"][4]["cash"] == 900
    assert out["ledger"][4]["receivable"] == 90
    assert out["ledger"][5]["cash"] == 990


@pytest.mark.parametrize("field", ["cash", "price", "fee", "quantity", "action", "signal", "date", "nav", "exposure"])
def test_tampering_rejected(field: str) -> None:
    a = _asset("588000")
    book = _run({a.code: a})
    first = book["trades"][0]
    if field in ("action", "signal", "date"):
        first[field] = "wrong"
    elif field == "nav":
        book["nav"][1] += 0.1
    elif field == "exposure":
        book["ledger"][1]["exposure"] += 0.1
    else:
        first[field] += 1
    with pytest.raises((ValueError, ArithmeticError)):
        audit(book, {a.code: a}, {"2024": {a.code: FAST}}, ONE)


def test_new_asset_and_price_rules_ignore_future_extremes() -> None:
    rows: list[dict] = []
    for i in range(180):
        close = 10 + i % 30
        rows.append(
            {
                "date": (date(2020, 1, 1) + timedelta(days=i)).isoformat(),
                "close": close,
                "high": close + 0.1,
                "low": close - 0.1,
                "volume": 500,
            }
        )
    before = build_asset("512400", rows[:125], rows[:125], None)
    copy = deepcopy(rows)
    copy[125].update(close=1000, high=1001)
    after = build_asset("512400", copy, copy, None)
    assert min(before.features) == rows[60]["date"]
    assert before.features == {d: x for d, x in after.features.items() if d <= rows[124]["date"]}
    for k, events in before.events.items():
        assert events == {d: x for d, x in after.events[k].items() if d <= rows[124]["date"]}
