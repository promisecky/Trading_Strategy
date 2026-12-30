"""现金新户、手工回单和独立模拟的回归与对抗测试。"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi import HTTPException, Response

from portfolio.analysis.focus.domestic.history import BOND
from portfolio.analysis.focus.refine import INCOME, TECH
from portfolio.v10 import api, service
from portfolio.v10.analysis.follow import Receipt, follow
from portfolio.v10.analysis.inputs import extend
from portfolio.v10.analysis.model import FIRST, NAMES, TERMS, Replay, replay
from portfolio.v10.analysis.planning import plan
from portfolio.v10.analysis.report import report

END = "2026-12-18"
START = "2026-07-02"
CASH = 1_000_000
CLOCK = {"expected": END, "next": "2026-12-21", "blocked": None}
PARTIAL = Receipt("2026-07-03", INCOME, "BUY", START, 131500, 10000, Decimal("1.45"), Decimal(5))


@pytest.fixture(scope="module")
def market() -> Replay:
    seed = service._seed()
    return replay(extend(seed, seed["tail"], seed["calendar"]))


def receipt(order: dict, quantity: int = 0, price: str = "0") -> Receipt:
    return Receipt(
        order["date"],
        order["code"],
        order["side"],
        order["origin"],
        order["ordered"],
        quantity,
        Decimal(price),
        Decimal(5 if quantity else 0),
    )


def test_same_rules_new_capital_and_old_control(market: Replay) -> None:
    assert TERMS.initial == CASH
    same, _ = follow(market, FIRST, CASH)
    assert same.book == market.book
    old, _ = follow(market, FIRST, 1_700_000)
    # 归档研究 2024-06-27 和 07-05 各 107 万份。工作台将这两笔按上限分在不同开盘。
    assert old.book["ledger"][-1]["value"] == pytest.approx(5087208.2944, abs=0.001)
    assert len(old.book["trades"]) == 123
    assert max(t["quantity"] for t in old.book["trades"]) == 1000000
    for signal in ("2024-06-26", "2024-07-04"):
        legs = [t["quantity"] for t in old.book["trades"] if t["code"] == TECH and t["signal"] == signal]
        assert legs == [1000000, 70000]
    assert market.book["ledger"][-1]["value"] != old.book["ledger"][-1]["value"] / 1.7


def test_open_with_cash_no_backfill_or_clock_reset(market: Replay) -> None:
    cases: list[list[Receipt] | None] = [[], None]
    for fills in cases:
        a, missing = follow(market, END, 385621, fills)
        row = report(a)
        assert not missing and not row["orders"] and not row["cycles"]
        assert row["initial"] == row["daily"][0]["cash"] == 385621
        assert row["summary"]["cagr"] is None and row["summary"]["sharpe"] is None
        assert row["daily"][0]["nav"] == 1
        p = plan(a, CLOCK)
        assert p["review_in"] == plan(market, CLOCK)["review_in"] == 0
        assert p["reserved"] == 0 and all(not x["held"] and not x["quantity"] for x in p["rows"])
        assert {x["code"] for x in p["rows"]} == set(NAMES)
    b, _ = follow(market, "2020-11-16", CASH)
    assert not b.book["ledger"][0]["units"]
    assert all(t["signal"] >= "2020-11-16" for t in b.book["trades"])


def test_prior_signal_supports_later_confirmation_but_no_inherited_order(market: Replay) -> None:
    a, _ = follow(market, "2026-07-30", CASH)
    result = report(a)
    miss = result["orders"][0]
    assert miss["code"] == TECH and "price" not in miss
    assert "2026-07-27" in miss["details"][0]
    assert "高于保护价" in miss["details"][2]
    assert not any(t["signal"] < "2026-07-30" for t in result["orders"])


def test_manual_wait_miss_partial_sell_and_fees(market: Replay) -> None:
    raw, tasks = follow(market, START, CASH, [])
    assert raw.book["dates"] == [START] and tasks[0]["ordered"] == PARTIAL.ordered
    assert plan(raw, CLOCK)["blocked"]
    fills = [PARTIAL]
    held, rest = follow(market, START, CASH, fills)
    assert held.book["ledger"][1]["units"] == {INCOME: 10000}
    assert held.book["ledger"][1]["cash"] == 985495
    assert rest[0]["date"] == "2026-07-06" and rest[0]["limit"] <= tasks[0]["limit"]
    fills.append(receipt(rest[0]))
    before, closing = follow(market, START, CASH, fills)
    assert closing[0]["ordered"] == 10000 and closing[0]["side"] == "SELL"
    assert before.book["dates"][-1] == "2026-07-20"
    partial, retry = follow(market, START, CASH, [*fills, receipt(closing[0], 5000, "1.533")])
    assert partial.book["ledger"][-1]["units"] == {INCOME: 5000}
    assert retry[0]["side"] == "SELL" and retry[0]["ordered"] == 5000
    partial_sale = report(partial)["orders"][-1]
    assert partial_sale["quantity"] == 5000 and partial_sale["ordered"] == 10000
    assert partial_sale["realized"]["profit"] == pytest.approx(407.5)
    assert partial_sale["realized"]["return_pct"] == pytest.approx(100 * 407.5 / 7252.5)
    done, check = follow(market, START, CASH, [*fills, receipt(closing[0], 10000, "1.533")])
    assert check[0]["code"] == BOND and check[0]["date"] == "2026-07-27"
    assert done.book["ledger"][-1]["cash"] == 1000820
    result = report(done)
    assert result["cycles"][0]["profit"] == pytest.approx(820)
    assert result["summary"]["fees"] == 10
    assert result["orders"][-1]["realized"]["profit"] == pytest.approx(820)
    assert result["orders"][-1]["realized"]["cost"] == pytest.approx(14505)


def test_dividends_replay_and_full_reconciliation(market: Replay) -> None:
    orders = report(market)["orders"]
    confirmations = [
        Receipt(
            t["date"],
            t["code"],
            t["action"],
            t["signal"],
            t["quantity"],
            t["quantity"] if t.get("price") else 0,
            Decimal(str(t.get("price", 0))),
            Decimal(str(t.get("fee", 0))),
        )
        for t in orders
    ]
    recorded, awaiting = follow(market, FIRST, CASH, confirmations)
    assert not awaiting
    assert recorded.book["ledger"] == market.book["ledger"]
    assert any(r["receivable"] > 0 for r in recorded.book["ledger"])
    assert recorded.book["pending"] == market.book["pending"]


def test_bad_inputs_and_cohort(market: Replay) -> None:
    for day, cash in [("2026-12-19", CASH), ("2017-02-05", CASH), (END, -1), (END, True)]:
        with pytest.raises(ValueError):
            follow(market, day, cash)
    invalid: list[dict] = [
        {"date": START},
        {"side": "SELL"},
        {"code": TECH},
        {"ordered": 131400},
        {"quantity": 0},
        {"quantity": 11},
        {"quantity": 140000},
        {"price": Decimal("1.60")},
        {"fee": Decimal(-1)},
    ]
    for change in invalid:
        with pytest.raises(ValueError):
            follow(market, START, CASH, [replace(PARTIAL, **change)])
    with pytest.raises(ValueError):
        follow(market, START, CASH, [PARTIAL, PARTIAL])
    first, orders = follow(market, "2026-03-23", CASH, [])
    assert len(orders) == 2 and first.book["ledger"][0]["cash"] == CASH
    with pytest.raises(ValueError):
        follow(market, "2026-03-23", CASH, [receipt(orders[0])])


def test_endpoint_binding_and_no_implicit_fill(market: Replay, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_current", lambda: (market, {"observed": END}, CLOCK))
    p = api.Tracking(start_date=START, budget=CASH, asof=END, mode="confirmed", receipts=[])
    response = Response()
    result = api.tracking(p, response)
    assert result["awaiting"] and result["plan"]["rows"] == []
    assert result["reference"] == CASH and not result["positions"]
    assert result["daily"][-1]["date"] == START
    assert response.headers["Cache-Control"] == "no-store"
    p.asof = START
    with pytest.raises(HTTPException) as exc:
        api.tracking(p, Response())
    assert exc.value.status_code == 409


def test_entry_permission_and_zero_to_one_day(market: Replay) -> None:
    # 只把截至当晚的行情窗口交给资金账户，防止依据次日开盘价反推手数。
    subset = [d for d in market.calendar if d <= START]
    assets = {c: replace(a, bars={d: v for d, v in a.bars.items() if d <= START}) for c, a in market.assets.items()}
    prior = replace(market, book={"dates": subset}, calendar=subset, assets=assets)
    cases: list[list[Receipt] | None] = [None, []]
    for inputs in cases:
        fresh, missing = follow(prior, START, CASH, inputs)
        assert not missing
        proposal = plan(fresh, {**CLOCK, "expected": START, "next": "2026-07-03"})
        item = next(t for t in proposal["rows"] if t["code"] == INCOME)
        assert item["price"] == 1.52 and item["quantity"] == PARTIAL.ordered
        assert item["amount"] == 199880 and item["fee"] == 99.94
        assert item["reserve"] == proposal["reserved"] == 199979.94
        assert item["target"] == pytest.approx(19.0412) and item["budget"] == pytest.approx(20.0)
        assert "1.436" in item["details"][0] and "1.552" in item["details"][0]
    tiny, _ = follow(prior, START, 100)
    assert not tiny.book["pending"]
