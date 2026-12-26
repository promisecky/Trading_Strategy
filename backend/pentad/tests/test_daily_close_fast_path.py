"""盘后日常收盘快路径：批量行情写当日日K，仅异常除权/拆分补拉 K 线。"""

from __future__ import annotations

from datetime import datetime

from pentad.composition import ensure_schemas
from pentad.core.db import get_conn
from pentad.finance.marketdata import adjustments as adjust_pure
from pentad.finance.marketdata import jobs

DAY = "2099-01-05"
PREV = "2099-01-02"


def test_infer_overlap_event_detects_same_day_ex_date_from_new_source_bar() -> None:
    stored = [
        {"date": "2098-12-26", "close": 99.0},
        {"date": "2098-12-29", "close": 100.0},
        {"date": "2098-12-30", "close": 101.0},
        {"date": PREV, "close": 102.0},
    ]
    source = [
        {"date": "2098-12-26", "close": 98.0},
        {"date": "2098-12-29", "close": 99.0},
        {"date": "2098-12-30", "close": 100.0},
        {"date": PREV, "close": 101.0},
        {"date": DAY, "close": 101.5},
    ]
    event = adjust_pure.infer_overlap_event(source, stored)
    assert event is not None
    assert event.ex_date == DAY
    assert event.kind == "cash_dividend"
    assert abs(event.factor - 1.0) < 1e-12
    assert abs(event.offset + 1.0) < 1e-12
    assert event.pre_samples == 4
    assert event.post_samples == 1


def test_quote_bar_builds_today_ohlcv_and_skips_stale_quote() -> None:
    bar = jobs._quote_bar(
        DAY,
        {
            "price": 4.2,
            "open": 4.1,
            "high": 4.25,
            "low": 4.05,
            "volume": 12345.0,
            "time": f"{DAY} 15:00:03",
        },
    )
    assert bar is not None
    assert bar["date"] == DAY
    assert bar["open"] == 4.1
    assert bar["close"] == 4.2
    assert bar["raw_close"] == 4.2
    assert bar["high"] == 4.25
    assert bar["low"] == 4.05
    assert bar["volume"] == 12345.0
    stale = jobs._quote_bar(
        DAY,
        {"price": 4.2, "time": "2098-12-31 15:00:00"},
    )
    assert stale is None


def test_quote_close_eligible_for_previous_day_only_before_open() -> None:
    from pentad.finance.marketdata.service import _can_use_quote_close

    class _Calendar:
        def is_trading_day(self, day: str) -> bool:
            return day in {"2026-12-23", "2026-12-24"}

        def last_trading_day(self, day: str) -> str | None:
            return "2026-12-23" if day >= "2026-12-23" else None

    calendar = _Calendar()
    assert _can_use_quote_close("2026-12-23", datetime(2026, 12, 24, 8, 30), calendar) is True
    assert _can_use_quote_close("2026-12-23", datetime(2026, 12, 24, 9, 15), calendar) is False
    assert _can_use_quote_close("2026-12-23", datetime(2026, 12, 24, 18, 30), calendar) is False
    assert _can_use_quote_close("2026-12-22", datetime(2026, 12, 24, 8, 30), calendar) is False
    assert _can_use_quote_close("2026-12-24", datetime(2026, 12, 24, 16, 14), calendar) is False
    assert _can_use_quote_close("2026-12-24", datetime(2026, 12, 24, 16, 15), calendar) is True


def test_reconcile_only_fetches_kline_when_prev_close_mismatches(monkeypatch) -> None:
    calls: list[dict] = []

    def fake_fetch(code, start_date=None, end_date=None, fq="qfq"):
        calls.append(
            {
                "code": code,
                "start_date": start_date,
                "end_date": end_date,
                "fq": fq,
            }
        )
        return [{"date": PREV, "close": 141.922}, {"date": DAY, "close": 140.799}]

    monkeypatch.setattr(jobs.kline_fetch, "fetch_kline", fake_fetch)
    monkeypatch.setattr(
        jobs.daily_repo,
        "window",
        lambda code, start, end: [
            {"date": PREV, "close": 141.922},
            {"date": DAY, "close": 140.799},
        ],
    )
    captured: dict = {}

    def fake_handle(code, source, stored):
        captured.update(code=code, source=source, stored=stored)
        return adjust_pure.InferredEvent(
            ex_date=DAY,
            factor=1.0,
            offset=-1.108,
            kind="cash_dividend",
            pre_samples=2,
            post_samples=1,
            residual=0.0,
        )

    monkeypatch.setattr(jobs, "_handle_adjust_event", fake_handle)
    calendar = ["2098-12-31", PREV, DAY]

    # 昨收一致：不触发补拉。
    matched = jobs._reconcile_quote_adjustment(
        "511010",
        DAY,
        PREV,
        calendar,
        {"price": 141.9, "prev_close": 141.922},
        141.922,
    )
    assert matched is None
    assert calls == []

    # 昨收不一致（XD）：补拉一次 qfq，且只把 day 之前的历史交给事件推断。
    event = jobs._reconcile_quote_adjustment(
        "511010",
        DAY,
        PREV,
        calendar,
        {"price": 140.799, "prev_close": 140.814},
        141.922,
    )
    assert event is not None and event.kind == "cash_dividend"
    assert len(calls) == 1
    assert calls[0]["code"] == "511010"
    assert calls[0]["fq"] == "qfq"
    assert calls[0]["end_date"] == DAY
    assert [row["date"] for row in captured["stored"]] == [PREV]


def test_backfill_daily_close_writes_quotes_and_falls_back_missing_history(monkeypatch) -> None:
    ensure_schemas()
    conn = get_conn()
    code_norm = "990001"
    code_xd = "990002"
    code_new = "990003"
    code_silent = "990004"
    codes = [code_norm, code_xd, code_new, code_silent]
    with conn:
        conn.execute("DELETE FROM etf_daily WHERE code IN (?, ?, ?, ?)", tuple(codes))
        conn.executemany(
            "INSERT OR REPLACE INTO etf_daily "
            "(date, code, open, close, high, low, volume, raw_close) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (PREV, code_norm, 4.0, 4.0, 4.0, 4.0, 100.0, 4.0),
                (PREV, code_xd, 141.922, 141.922, 141.922, 141.922, 100.0, 141.922),
            ],
        )

    reconcile_calls: list[tuple[str, float]] = []

    def fake_reconcile(code, day, prev_day, calendar, quote, stored_prev):
        reconcile_calls.append((code, stored_prev))
        return adjust_pure.InferredEvent(
            ex_date=day,
            factor=1.0,
            offset=-1.108,
            kind="cash_dividend",
            pre_samples=2,
            post_samples=1,
            residual=0.0,
        )

    fallback_calls: list[list[str]] = []

    def fake_backfill(codes=None, on_progress=None, **kwargs):
        fallback_calls.append(list(codes or []))
        return {"etfs": len(codes or []), "rows": 1, "blocked": False, "list_dates": 0}

    monkeypatch.setattr(jobs, "_reconcile_quote_adjustment", fake_reconcile)
    monkeypatch.setattr(jobs, "backfill_daily", fake_backfill)
    quotes = {
        code_norm: {
            "price": 4.1,
            "prev_close": 4.0,
            "open": 4.05,
            "high": 4.12,
            "low": 4.01,
            "volume": 500.0,
            "time": f"{DAY} 15:00:00",
        },
        code_xd: {
            "price": 140.799,
            "prev_close": 140.814,
            "open": 140.807,
            "high": 140.877,
            "low": 140.754,
            "volume": 600.0,
            "time": f"{DAY} 15:00:00",
        },
        code_new: {
            "price": 1.01,
            "prev_close": 1.0,
            "open": 1.0,
            "high": 1.02,
            "low": 0.99,
            "volume": 700.0,
            "time": f"{DAY} 15:00:00",
        },
    }
    try:
        result = jobs.backfill_daily_close(
            DAY,
            codes=codes,
            quotes=quotes,
            calendar=[PREV, DAY],
        )
    finally:
        with conn:
            conn.execute("DELETE FROM etf_daily WHERE code IN (?, ?, ?, ?)", tuple(codes))

    assert {code for code, _ in reconcile_calls} == {code_xd}
    assert reconcile_calls == [(code_xd, 141.922)]
    assert fallback_calls == [[code_new]]
    assert result["source"] == "quotes"
    assert result["etfs"] == 4
    assert result["rows"] == 3
    assert result["fallback_codes"] == 1
    assert len(result["adjustments"]) == 1
    assert result["adjustments"][0]["code"] == code_xd


def test_backfill_daily_close_falls_back_when_quotes_are_for_other_day(monkeypatch) -> None:
    ensure_schemas()
    conn = get_conn()
    code = "990005"
    with conn:
        conn.execute("DELETE FROM etf_daily WHERE code=?", (code,))
        conn.execute(
            "INSERT OR REPLACE INTO etf_daily "
            "(date, code, open, close, high, low, volume, raw_close) "
            "VALUES (?, ?, 4.0, 4.0, 4.0, 4.0, 100.0, 4.0)",
            (PREV, code),
        )
    fallback_calls: list[list[str]] = []

    def fake_backfill(codes=None, on_progress=None, **kwargs):
        fallback_calls.append(list(codes or []))
        return {"etfs": len(codes or []), "rows": 1, "blocked": False, "list_dates": 0}

    monkeypatch.setattr(jobs, "backfill_daily", fake_backfill)
    quotes = {
        code: {
            "price": 4.1,
            "prev_close": 4.0,
            "open": 4.05,
            "high": 4.12,
            "low": 4.01,
            "volume": 500.0,
            "time": f"{PREV} 15:00:00",
        }
    }
    try:
        result = jobs.backfill_daily_close(
            DAY,
            codes=[code],
            quotes=quotes,
            calendar=[PREV, DAY],
        )
    finally:
        with conn:
            conn.execute("DELETE FROM etf_daily WHERE code=?", (code,))
    assert fallback_calls == [[code]]
    assert result["source"] == "kline_fallback"
    assert result["rows"] == 1
