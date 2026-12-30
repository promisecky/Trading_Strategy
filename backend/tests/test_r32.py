"""R32-I 冻结账本、净卖款约束、实际回单与版本隔离。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi import HTTPException, Response

from portfolio.analysis.focus.continuous.verify import verify
from portfolio.analysis.focus.domestic.history import BOND
from portfolio.analysis.focus.refine import SMALL
from portfolio.v10 import api, service
from portfolio.v10.analysis.follow import Receipt, follow
from portfolio.v10.analysis.leader import PAIR
from portfolio.v10.analysis.model import SESSIONS, TERMS, Replay, replay
from portfolio.v10.analysis.planning import plan
from portfolio.v10.analysis.r32 import panic_days, weight
from portfolio.v10.analysis.report import report

# 离线研究 I.Z0 原始输出，含每日现金、股数、成交、预算恢复及未成交。
LEGACY = "e1cf3ec8ced0d1519e8c78a60498479f27ac296facadee0be9ebe44cf5c1c8f2"
# R37 独立研究 expire 对照，逐笔核对后固定。
EXPECTED = "be313bbc65b926642858e340edc26e5cac6ad0f80df0d927ef78e780582a4eae"
LAST_QUOTE = "2018-07-16"
LAST_FILL = "2018-07-17"
START = "2025-03-03"
SIGNAL = "2025-04-07"
SALE = "2025-04-08"


@pytest.fixture(scope="module")
def candidate() -> Replay:
    return service._leader(replay(service._seed()), candidate=True)


def _digest(b: dict) -> str:
    seq = [b[k] for k in ("trades", "attempts", "missed", "nav", "releases", "ledger")]
    return hashlib.sha256(json.dumps(seq, sort_keys=True).encode()).hexdigest()


def test_archive(candidate: Replay) -> None:
    assert _digest(candidate.book) == EXPECTED
    data = report(candidate)
    assert data["version"] == "R32-I" and len(data["names"]) == 6
    assert data["summary"]["cagr"] == pytest.approx(17.24139726742)
    assert all(t["reason"] for t in data["orders"])
    assert all(bool(t["realized"]) == (t["action"] == "SELL" and bool(t.get("price"))) for t in data["orders"])
    for cycle in data["cycles"]:
        if cycle["exit"]:
            sales = [
                t["realized"]
                for t in data["orders"]
                if t["realized"] and t["code"] == cycle["code"] and cycle["entry"] <= t["date"] <= cycle["exit"]
            ]
            assert sum(x["profit"] for x in sales) == pytest.approx(cycle["profit"])
            assert sum(x["cost"] for x in sales) == pytest.approx(cycle["cost"])
    assert any("国债卖款" in t["details"][1] for t in data["orders"])
    assert not any(t["code"] == BOND and "长期底仓" in t["reason"] for t in data["orders"])


def test_modified_credit(candidate: Replay) -> None:
    b = candidate.book
    fake = dict(b, releases=[dict(x, credit=x["credit"] + 1) for x in b["releases"]])
    with pytest.raises(ArithmeticError):
        verify(fake, candidate.assets, candidate.pool, TERMS, SESSIONS, economical=True, release=(BOND, PAIR))


def test_cash_start(candidate: Replay) -> None:
    r, _ = follow(candidate, SIGNAL, TERMS.initial)
    assert not r.book["ledger"][0]["units"]
    assert all(t["signal"] != SIGNAL for t in r.book["releases"])
    assert not plan(r, {"expected": SIGNAL, "blocked": ""})["rows"]


@pytest.mark.parametrize(("bond", "small"), [(0, 1), (1, 0), (1, 1), (2, 2)])
def test_actual_fills(candidate: Replay, bond: int, small: int) -> None:
    sim = follow(candidate, START, TERMS.initial)[0]
    assert any(t["signal"] == SIGNAL and t["code"] == SMALL for t in sim.book["releases"])
    receipts = []
    proceeds = Decimal(0)
    for t in sim.book["trades"]:
        if t["date"] > SALE:
            break
        n = t["quantity"]
        qty = n
        if t["date"] == SALE and t["code"] in (SMALL, BOND):
            ratio = bond if t["code"] == BOND else small
            qty = n // ratio // 100 * 100 if ratio else 0
        price = Decimal(str(t["price"])) if qty else Decimal(0)
        fee = Decimal(str(t["fee"])) if t["date"] < SALE else Decimal(5) if qty else Decimal(0)
        if t["code"] == BOND and t["date"] == SALE:
            proceeds = price * qty - fee
        receipts.append(Receipt(t["date"], t["code"], t["action"], t["signal"], n, qty, price, fee))
    actual, due = follow(candidate, START, TERMS.initial, receipts)
    rows = [t for t in actual.book["releases"] if t["signal"] == SIGNAL and t["code"] == SMALL]
    assert bool(rows) == bool(bond and small)
    if rows:
        assert rows[0]["credit"] <= float(proceeds)
        assert any(o["date"] > SALE and o["code"] == SMALL and o["limit"] <= rows[0]["limit"] for o in due)


def test_panic_and_version() -> None:
    rows = [{"date": str(i), "change_pct": 0.0} for i in range(250)]
    rows.append({"date": "250", "change_pct": -1.0})
    assert panic_days(rows) == {"250"}
    assert weight(0.9) == pytest.approx(0)
    assert weight(0.95) == pytest.approx(0.5)
    assert weight(1.1) == 1
    with pytest.raises(HTTPException) as exc:
        api.overview(Response(), leader=True, candidate=True)
    assert exc.value.status_code == 422


def test_old_book_and_cutover(candidate: Replay) -> None:
    dates = candidate.book["dates"]
    legacy, _ = follow(candidate, dates[0], TERMS.initial, expiry_after=None)
    assert _digest(legacy.book) == LEGACY
    late, _ = follow(candidate, dates[0], TERMS.initial, expiry_after=LAST_FILL)
    early, _ = follow(candidate, dates[0], TERMS.initial, expiry_after=LAST_QUOTE)
    assert _digest(late.book) == LEGACY
    assert _digest(early.book) == EXPECTED
    assert _digest(candidate.book) == EXPECTED


def test_third_open_and_profit_addition(candidate: Replay) -> None:
    dates = candidate.book["dates"]
    partial = replace(candidate, book={"dates": [d for d in dates if d <= LAST_QUOTE]})
    original, _ = follow(partial, dates[0], TERMS.initial, expiry_after=None)
    updated, _ = follow(partial, dates[0], TERMS.initial)
    assert updated.book == original.book
    (ticket,) = original.book["pending"]
    assert ticket["code"] == SMALL and ticket["units"] == 16000
    assert ticket["origin"] == "2018-07-12"
    adds = [t for t in candidate.book["trades"] if t["signal"] == LAST_FILL and t["code"] == SMALL + "+"]
    assert [(t["date"], t["quantity"]) for t in adds] == [
        ("2018-07-18", 15300),
        ("2018-07-19", 15300),
        ("2018-07-20", 15200),
    ]


def test_confirmed_cutover_preserves_partial_and_pending(candidate: Replay) -> None:
    start = "2018-07-12"
    sim, _ = follow(candidate, start, TERMS.initial, expiry_after=None)
    receipts = [
        Receipt(
            t["date"],
            t["code"],
            t["action"],
            t["signal"],
            t["quantity"],
            t["quantity"] if t["date"] != LAST_FILL else 100,
            Decimal(str(t["price"])),
            Decimal(5),
        )
        for t in sim.book["trades"]
        if t["date"] <= LAST_FILL
    ]
    assert len(receipts) == 3
    old, pending = follow(candidate, start, TERMS.initial, receipts, expiry_after=None)
    same, same_pending = follow(candidate, start, TERMS.initial, receipts, expiry_after=LAST_FILL)
    assert old.book == same.book and pending == same_pending
    fixed, due = follow(candidate, start, TERMS.initial, receipts, expiry_after=LAST_QUOTE)
    assert fixed.book["trades"] == old.book["trades"][: len(receipts)]
    assert fixed.book["trades"][-1]["quantity"] == 100
    assert due[0]["code"] == SMALL + "+" and due[0]["date"] == "2018-07-18"


def test_tracking_guards(candidate: Replay, monkeypatch: pytest.MonkeyPatch) -> None:
    end = candidate.book["dates"][-1]
    clock = {"blocked": "", "expected": end}
    monkeypatch.setattr(api, "_current", lambda *_: (candidate, {"observed": end}, clock))
    account = api.Tracking(
        start_date=START, budget=TERMS.initial, asof=end, mode="confirmed", receipts=[], candidate=True
    )
    legacy = api.tracking(account, Response())
    assert legacy["expiry_after"] is None
    account.expiry_after = end
    switched = api.tracking(account, Response())
    assert switched["expiry_after"] == end
    assert switched["awaiting"] == legacy["awaiting"] and switched["awaiting"]
    assert switched["plan"]["rows"] == []
    assert switched["reference"] == legacy["reference"]
    for cutoff in (LAST_FILL, "2025-04-06", "2099-01-01"):
        account.expiry_after = cutoff
        with pytest.raises(HTTPException) as exc:
            api.tracking(account, Response())
        assert exc.value.status_code == 422
