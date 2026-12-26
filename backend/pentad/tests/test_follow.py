"""跟投回放的资金、时序、交易日、陈旧数据与复权反例。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from pentad.core import filelock
from pentad.core.revision import bump
from pentad.follow.ledger import Book, requests
from pentad.follow.replay import fill
from pentad.follow.service import Request, query
from pentad.integration import pentad_app

DAY = "2026-12-17"
LAST = "2026-12-18"
NOW = datetime(2026, 12, 18, 18)
NEXT = "2026-12-21"
CODE = "510300"
FEE = D(".0005")


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE app_meta(key TEXT PRIMARY KEY,value TEXT,updated_at TEXT);
    CREATE TABLE trade_calendar(date TEXT);
    INSERT INTO trade_calendar VALUES('2026-12-17'),('2026-12-18'),('2026-12-21');
    CREATE TABLE allweather_state_daily(date,state,macro_date,data_status,positions_count,cash_weight,
      reason,regime,is_rebalance,hs300_close,hs300_ma250,breadth60,up_ratio_ma10,overlay_exposure,
      qfq_revision,rule_version,nav_start,nav);
    CREATE TABLE etfs(code,name);
    INSERT INTO etfs VALUES('510300','300ETF');
    CREATE TABLE allweather_position_daily(date,code,weight,price_date,stale);
    CREATE TABLE etf_daily(date,code,open,close,low,high,raw_close,volume);
    CREATE TABLE etf_adjust_event(code,ex_date,kind,offset);
    CREATE TABLE fact_macro_daily(signal_date,hs300_close,breadth60);
    CREATE TABLE ranking_daily(signal_date,strategy,code,rank);
    CREATE TABLE ranking_run(signal_date,strategy,status,data_through,shares_through,qfq_revision,rows_total);
    """)
    for k in (
        "qfq_revision",
        "etf_category_revision",
        "share_scale_revision",
        "derived_qfq_revision",
        "derived_category_revision",
        "derived_share_scale_revision",
    ):
        c.execute("INSERT INTO app_meta VALUES(?,'1','')", (k,))
    for d in (DAY, LAST):
        c.execute(
            "INSERT INTO allweather_state_daily VALUES(?,'attack',?,'ok',1,0,'entry','bull',?,4,3,.5,.6,1,'1','v9',1,1)",
            (d, d, int(d == DAY)),
        )
        c.execute("INSERT INTO etf_daily VALUES(?,?,1,1,.9,1.1,1,100000)", (d, CODE))
        c.execute("INSERT INTO allweather_position_daily VALUES(?,?,1,?,0)", (d, CODE, d))
        c.execute("INSERT INTO fact_macro_daily VALUES(?,4,.5)", (d,))
    for k in ("attack", "defense"):
        c.execute("INSERT INTO ranking_run VALUES(?,?,'ok',?,?,'1',1)", (LAST, k, LAST, DAY))
        c.execute("INSERT INTO ranking_daily VALUES(?,?,'510300',1)", (LAST, k))
    yield c
    c.close()


def args(**kwargs: object) -> Request:
    return Request.model_validate({"start_date": DAY, "capital": 10000, "verified": LAST, **kwargs})


def test_portfolio_independent(db: sqlite3.Connection) -> None:
    r = query(db, args(), NOW)
    assert r["plan"]["next_day"] == NEXT and not r["plan"]["errors"]
    assert r["sim"]["fills"][0]["date"] == LAST and r["sim"]["cash"] < 10000
    assert r["real"]["holdings"] == [] and r["real"]["cash"] == 10000
    ticket = r["plan"]["orders"][0]
    assert ticket["qty"] == 9700 and ticket["limit"] == 1.02
    assert ticket["fee"] == 5 and r["plan"]["remaining"] == 101
    assert not query(db, args(start_date=LAST), NOW)["plan"]["orders"]
    assert query(db, args(start_date=LAST, join=True), NOW)["plan"]["orders"]


def test_receipt(db: sqlite3.Connection) -> None:
    item = {"id": "a", "day": LAST, "code": CODE, "qty": 300, "price": 1, "fee": 5}
    r = query(db, args(receipts=[item]), NOW)
    assert r["real"]["cash"] == 9695 and r["plan"]["orders"][0]["held"] == 300
    assert r["plan"]["orders"][0]["qty"] < 9700
    assert not query(db, args(verified=None), NOW)["plan"]["orders"]
    for receipts in (
        [item, item],
        [{**item, "qty": -1}],
        [{**item, "qty": 101}],
        [{**item, "day": NEXT}],
        [{**item, "price": 1000}],
    ):
        with pytest.raises(ValueError):
            query(db, args(receipts=receipts), NOW)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM trade_calendar WHERE date='2026-12-21'",
        "UPDATE allweather_position_daily SET stale=1 WHERE date='2026-12-18'",
        "UPDATE allweather_position_daily SET weight=0.8",
        "UPDATE allweather_state_daily SET data_status='degraded'",
        "DELETE FROM ranking_daily",
        "DELETE FROM fact_macro_daily",
        "UPDATE ranking_run SET shares_through=signal_date",
        "UPDATE etf_daily SET raw_close=NULL",
        "UPDATE etf_daily SET raw_close=1.5",
        "UPDATE app_meta SET value='2' WHERE key='derived_category_revision'",
        "INSERT INTO etf_adjust_event VALUES('510300','2026-12-21','mixed',0)",
    ],
)
def test_fail_closed(db: sqlite3.Connection, sql: str) -> None:
    db.execute(sql)
    r = query(db, args(), NOW)
    assert r["plan"]["errors"] and not r["plan"]["orders"]


def test_cutoff(db: sqlite3.Connection) -> None:
    for dt in (datetime(2026, 12, 18, 14), datetime(2026, 12, 21, 9, 15), datetime(2026, 12, 22, 8)):
        assert not query(db, args(), dt)["plan"]["orders"]
    assert query(db, args(), datetime(2026, 12, 21, 9, 14))["plan"]["orders"]


def test_no_recycle_or_chase() -> None:
    h = Book(D(5), {"old": 1000}, {"old": D(1)})
    row = {"open": 1, "close": 1, "high": 1.1, "low": 0.9, "volume": 2000, "raw_close": 1}
    prices = {"old": row, "new": row}
    orders = requests(h, prices, {"new": 1}, FEE, D(".02"), "切换")
    assert [t["qty"] for t in orders] == [-1000, 0]
    fill(h, orders, LAST, prices, FEE)
    assert h.cash == 1000 and not h.shares
    next_orders = requests(h, prices, {"new": 1}, FEE, D(".02"), "切换")
    fill(h, next_orders, NEXT, {"new": {**row, "open": 1.03}}, FEE)
    assert h.cash == 1000 and not h.shares


def test_monotonic_and_lock(db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("pentad.core.revision.time.time_ns", lambda: 100)
    assert int(bump(db, "rev")) == 100 and int(bump(db, "rev")) == 101
    monkeypatch.setattr(filelock, "SCHEDULER_LOCK_PATH", tmp_path / "clock")
    handle = filelock.acquire_scheduler_lock()
    assert handle and filelock.acquire_scheduler_lock() is None
    handle.release()
    handle.release()
    second = filelock.acquire_scheduler_lock()
    assert second
    second.release()
    assert "/api/follow/replay" in pentad_app.openapi()["paths"]
