"""R32-I 冻结账本、净卖款约束、实际回单与版本隔离。"""

from __future__ import annotations

import hashlib
import json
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
EXPECTED = "e1cf3ec8ced0d1519e8c78a60498479f27ac296facadee0be9ebe44cf5c1c8f2"
START = "2025-03-03"
SIGNAL = "2025-04-07"
SALE = "2025-04-08"


@pytest.fixture(scope="module")
def candidate() -> Replay:
    return service._leader(replay(service._seed()), candidate=True)


def test_archive(candidate: Replay) -> None:
    b = candidate.book
    seq = [b[k] for k in ("trades", "attempts", "missed", "nav", "releases", "ledger")]
    assert hashlib.sha256(json.dumps(seq, sort_keys=True).encode()).hexdigest() == EXPECTED
    data = report(candidate)
    assert data["version"] == "R32-I" and len(data["names"]) == 6
    assert data["summary"]["cagr"] == pytest.approx(17.25452044336)
    assert all(t["reason"] for t in data["orders"])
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
