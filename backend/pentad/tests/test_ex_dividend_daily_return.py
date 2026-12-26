"""除权日当日涨跌回归测试：上游已调整的昨收必须优先于旧复权基准 checkpoint。"""

from __future__ import annotations

import sqlite3

from pentad.composition import ensure_schemas
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.engine.execution.valuation import mark_holdings_to_close
from pentad.finance.allweather.engine.models import Holding, Quote
from pentad.finance.allweather.numpy_tasks.facts import BatchFactsRepository
from pentad.finance.rankings import build
from pentad.finance.today.view import settled


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.executemany(
            "INSERT INTO trade_calendar (date) VALUES (?)",
            [("2026-12-21",), ("2026-12-22",)],
        )
        conn.executemany(
            "INSERT INTO etf_daily (date, code, close, raw_close) VALUES (?, ?, ?, ?)",
            [
                ("2026-12-21", "511010", 140.814, 141.922),
                ("2026-12-22", "511010", 140.756, 140.756),
            ],
        )
    return conn


def test_valuation_uses_ex_dividend_prev_close() -> None:
    holding = Holding(
        code="511010",
        name="国债ETF国泰",
        weight=0.6,
        close=141.922,
        price_date="2026-12-21",
        entry_date="2026-12-01",
    )
    quote = Quote(
        code="511010",
        close=140.756,
        price_date="2026-12-22",
        stale=False,
        prev_close=140.814,
    )
    marked = mark_holdings_to_close(
        [holding], 0.4, {"511010": quote}, "2026-12-22", sleeve="attack"
    )
    expected = 140.756 / 140.814 - 1.0
    assert abs(marked.day_return - 0.6 * expected) < 1e-12
    row = marked.pnl[0]
    assert row.close_start == 140.814
    assert abs(row.day_return - expected) < 1e-12
    assert abs(row.contribution - 0.6 * expected) < 1e-12


def test_repository_exposes_previous_adjusted_close() -> None:
    conn = _conn()
    facts = FactsRepository(conn)
    quotes = facts.quotes_for("2026-12-22", {"511010"})
    assert quotes["511010"].prev_close == 140.814
    batch = BatchFactsRepository(conn, "2026-12-21", "2026-12-22", base=facts)
    batch_quotes = batch.quotes_for("2026-12-22", {"511010"})
    assert batch_quotes["511010"].prev_close == 140.814
    conn.close()


def test_settled_ranking_pct_uses_adjusted_close_not_raw_close() -> None:
    conn = _conn()
    quotes = settled._quotes(conn, "2026-12-22")
    close, pct = quotes["511010"]
    assert close == 140.756
    assert pct is not None and abs(pct - (140.756 / 140.814 - 1.0)) < 1e-12
    conn.close()


def test_intraday_defense_payload_uses_live_quote_pct(monkeypatch) -> None:
    conn = _conn()
    monkeypatch.setattr(
        build,
        "build_attack_day",
        lambda *args, **kwargs: ([], {}),
    )
    monkeypatch.setattr(
        build,
        "build_defense_day",
        lambda *args, **kwargs: (
            [{"code": "511010", "rank": 1, "score": 0.8, "status": "selected"}],
            {
                "details": {
                    "511010": {
                        "code": "511010",
                        "rank": 1,
                        "score": 0.8,
                        "last_pct": -0.008202,
                        "selected": True,
                    }
                }
            },
        ),
    )
    _, defense = build.build_intraday_rankings(
        conn,
        "2026-12-22",
        {
            "511010": {
                "price": 140.756,
                "prev_close": 140.814,
                "pct": -0.000412,
                "time": "2026-12-22 11:01:27",
            }
        },
    )
    row = defense["rows"][0]
    assert row["last_pct"] == -0.000412
    assert row["last_close"] == 140.756
    conn.close()
