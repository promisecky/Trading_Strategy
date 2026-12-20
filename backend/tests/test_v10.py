"""V10 锁定历史账本、开盘委托和增量链路的对抗测试。"""

from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException, Response

from base.fetch.v10 import dividends
from portfolio.analysis.focus.domestic.history import BOND, GOLD
from portfolio.analysis.focus.refine import BUY, INCOME, SELL, SMALL, TECH
from portfolio.v10 import api, service
from portfolio.v10.analysis.inputs import ANNOUNCED, CHINA, extend, window
from portfolio.v10.analysis.model import FIRST, FROZEN, NAMES, Replay, replay
from portfolio.v10.analysis.planning import plan
from portfolio.v10.analysis.report import bars, report

END = "2026-12-18"
NEXT = "2026-12-21"
ZEROES = dict.fromkeys(NAMES, 0)
CLOCK = {"expected": END, "next": NEXT, "blocked": None}


@pytest.fixture(scope="module")
def history() -> Replay:
    seed = service._seed()
    return replay(extend(seed, seed["tail"], seed["calendar"]))


def test_frozen_reconciliation(history: Replay) -> None:
    frozen = replay(service._seed())
    b = frozen.book
    assert b["dates"][0] == FIRST and b["dates"][-1] == FROZEN
    assert len(b["dates"]) == 2397
    assert b["ledger"][-1]["value"] == pytest.approx(3013317.2104, abs=1e-5)
    assert len(b["trades"]) == 114 and len(b["missed"]) == 1
    assert history.book["ledger"][:2397] == b["ledger"]
    assert history.book["trades"] == b["trades"]
    results = report(history)
    assert results["summary"]["drawdowns"][0]["mdd"] == pytest.approx(-5.5981)
    assert results["summary"]["closed"] == 46 and results["summary"]["wins"] == 31
    assert results["daily"][-1]["value"] == pytest.approx(3013082.2104, abs=1e-5)
    for year in results["years"].values():
        assert sum(year["funds"].values()) == pytest.approx(year["profit"], abs=0.001)
    assert all(x["signal"] <= x["quote"] < x["date"] for x in results["orders"])
    for c in NAMES:
        quotes = {t["date"]: t for t in bars(history, c)}
        assert all(t["price"] == quotes[t["date"]]["open"] for t in b["trades"] if t["code"] == c)


def test_clock_and_blocked(history: Replay) -> None:
    days = service._seed()["calendar"]
    for ts in ("2026-12-18 15:00", "2026-12-19 12:00", "2026-12-21 09:24"):
        clock = window(days, datetime.fromisoformat(ts).replace(tzinfo=CHINA))
        assert (clock["expected"], clock["next"], clock["blocked"]) == (END, NEXT, None)
    for ts in ("2026-12-21 09:25", "2026-12-21 14:59", "2026-12-21 15:00", "2027-01-04 10:00"):
        clock = window(days, datetime.fromisoformat(ts).replace(tzinfo=CHINA))
        assert not plan(history, clock)["rows"]
        assert plan(history, clock, Decimal(1), ZEROES)["blocked"]


def test_no_chasing_and_no_rebalance(history: Replay) -> None:
    model = plan(history, CLOCK)
    detail = {row["code"]: row["observation"] for row in model["rows"]}
    assert "未确认" in detail[TECH] and "12-17" in detail[TECH]
    assert "9.093" in detail[GOLD] and "8.810" in detail[GOLD]
    assert "十日低" in detail[INCOME]
    assert model["review_in"] == 0 and model["reserved"] == 0
    assert sum(x["held"] for x in model["rows"]) == 2500
    assert [x["side"] for x in model["rows"] if x["code"] == BOND] == ["HOLD"]
    trial = plan(history, CLOCK, Decimal(100000), ZEROES)
    assert not any(x["quantity"] or x["price"] for x in trial["rows"])
    assert [x["side"] for x in trial["rows"] if x["code"] == BOND] == ["CHECK"]
    for cash, units in [(0, ZEROES), (-1, ZEROES), (1, {}), (1, {**ZEROES, TECH: -1}), (1, {**ZEROES, TECH: True})]:
        with pytest.raises(ValueError):
            plan(history, CLOCK, Decimal(cash), units)


def test_actual_gap_buy_replay(history: Replay) -> None:
    d = "2026-07-30"
    n = history.book["dates"].index(d) + 1
    past = replace(
        history, book={**history.book, "dates": history.book["dates"][:n], "ledger": history.book["ledger"][:n]}
    )
    portfolio = past.book["ledger"][-1]
    units = {**ZEROES, **portfolio["units"]}
    result = plan(past, {**CLOCK, "expected": d}, Decimal(str(portfolio["cash"])), units)
    order = next(x for x in result["rows"] if x["code"] == TECH)
    assert (order["side"], order["price"], order["quantity"]) == (BUY, 1.752, 255900)
    assert history.assets[TECH].bars["2026-07-31"]["open"] > order["price"]
    assert result["reserved"] <= portfolio["cash"]


def test_same_open_cannot_reuse_proceeds(history: Replay) -> None:
    assets = dict(history.assets)
    for c, side in ((SMALL, SELL), (INCOME, BUY), (GOLD, BUY)):
        assets[c] = replace(assets[c], events={history.pool[c]: {END: side}})
    trial = replace(history, assets=assets)
    units = {**ZEROES, SMALL: 1000000}
    result = plan(trial, CLOCK, Decimal(0), units)
    assert [x["side"] for x in result["rows"] if x["quantity"]] == [SELL]
    result = plan(trial, CLOCK, Decimal(5000), units)
    assert 0 < result["reserved"] <= 5000
    for order in result["rows"]:
        if order["side"] == BUY:
            assert order["quantity"] % 100 == 0 and order["quantity"] <= order["capacity"]
            assert order["reserve"] == pytest.approx(order["quantity"] * order["price"] + 5)


def test_incremental_corruption() -> None:
    seed = service._seed()
    tail = seed["tail"]
    for bad in (tail[1:], tail[::-1], tail + tail):
        with pytest.raises(ValueError):
            extend(seed, bad, seed["calendar"])
    for bad_key in ("margin", "turnover", "shares", "quotes"):
        rows = deepcopy(tail)
        if bad_key == "shares":
            del rows[-1]["shares"][TECH]
        elif bad_key == "quotes":
            rows[-1]["quotes"][TECH]["s"][1] += 0.001
        else:
            rows[-1][bad_key] = float("nan")
        with pytest.raises(ValueError):
            extend(seed, rows, seed["calendar"])
    assert seed["market"][-1]["date"] == FROZEN


def test_distributions() -> None:
    row = "<tr>2026-12-18 2026-12-21 每10份派现金0.20元 2026-12-24</tr>"
    assert dividends(row) == {NEXT: list(ANNOUNCED[INCOME][1:])}
    for invalid in ("bad", row + row, row.replace("0.20", "x")):
        with pytest.raises(ValueError):
            dividends(invalid)
    seed = service._seed()
    extra = dict(seed["tail"][-1], date=NEXT, previous=END, seen=NEXT + "T19:00:00+08:00")
    rows = [*seed["tail"], extra]
    with pytest.raises(ValueError, match="除息"):
        extend(seed, rows, seed["calendar"])
    extra["events"] = {INCOME: dividends(row)[NEXT]}
    assert extend(seed, rows, seed["calendar"])["bars"][INCOME][-1]["dps"] == 0.02


def test_cache_and_stale_request(history: Replay, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(service, "ROOT", tmp_path)
    monkeypatch.setattr(service, "_context", lambda: (service._seed()["calendar"], CLOCK, {}))
    monkeypatch.setattr(service, "_collect", lambda *_: pytest.fail("账本已最新，不应联网"))
    assert "无需更新" in service.refresh()["message"]
    monkeypatch.setattr(api, "_current", lambda: (history, {}, CLOCK))
    with pytest.raises(HTTPException) as exc:
        api.estimate(api.Account(date=FROZEN, cash=Decimal(10), units=ZEROES), Response())
    assert exc.value.status_code == 409
    (tmp_path / f"bad_{hashlib.sha256(b'other').hexdigest()}.json").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="摘要"):
        service._rows()


def test_history_amendments_and_units() -> None:
    seed = service._seed()
    anchor = seed["tail"][-1]
    prices = {c: {END: q} for c, q in anchor["quotes"].items()}
    events: dict[str, dict] = {c: {} for c in NAMES}
    service._check_previous(anchor, prices, events, {})
    with pytest.raises(ValueError, match="行情"):
        service._check_previous(anchor, {**prices, SMALL: {}}, events, {})
    with pytest.raises(ValueError, match="分红"):
        service._check_previous(anchor, prices, {**events, BOND: {END: [0.1, NEXT]}}, {})
    with pytest.raises(ValueError, match="份额"):
        service._check_previous(anchor, prices, events, {"shares": {anchor["previous"]: {TECH: 1}}})
    for field in ("margin", "turnover", "shares", "seen"):
        tail = deepcopy(seed["tail"])
        if field == "shares":
            tail[-1][field][TECH] *= 10000
        elif field == "seen":
            tail[-1]["seen"] = END + "T14:59:00+08:00"
        else:
            tail[-1][field] *= 10000
        with pytest.raises(ValueError, match="单位|采样"):
            extend(seed, tail, seed["calendar"])


def test_collect_partial_and_lag(monkeypatch: pytest.MonkeyPatch) -> None:
    anchor, day, following = service._seed()["tail"]
    db = {
        "turnover": {d["date"]: d["turnover"] for d in (day, following)},
        "margin": {d["previous"]: d["margin"] for d in (day, following)},
        "shares": {day["previous"]: day["shares"]},
    }

    def quotes(code: str, start: str, end: str) -> dict:
        assert (start, end) == (anchor["date"], END)
        return {d["date"]: d["quotes"][code] for d in (anchor, day, following)}

    monkeypatch.setattr(service.v10, "quotes", quotes)
    monkeypatch.setattr(service.v10, "actions", lambda _: {})
    monkeypatch.setattr(service.v10, "shares", lambda *_: {})
    monkeypatch.setattr(service.v10, "turnover", lambda *_: pytest.fail("已覆盖成交额"))
    monkeypatch.setattr(service.v10, "financing", lambda: pytest.fail("已覆盖融资"))
    rows = service._collect([day["date"], END], anchor, db)
    assert len(rows) == 1 and {**rows[0], "seen": day["seen"]} == day
    with pytest.raises(ValueError, match="未齐"):
        service._collect([day["date"], END], anchor, {**db, "shares": {}})
