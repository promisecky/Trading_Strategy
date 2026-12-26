"""今日页换仓读模型：模拟/正式/最近换仓与 14:30 提示窗口状态机。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from pentad.application.queries import today_rebalance
from pentad.application.queries.today import common as today_common
from pentad.composition import ensure_schemas
from pentad.finance.allweather.reasons import reason_text
from pentad.finance.allweather.runtime import official
from pentad.finance.today.data.store import save_snapshot

DATES = (
    "2015-01-05",
    "2015-01-06",
    "2015-01-07",
    "2015-01-08",
    "2015-01-09",
    "2015-01-12",
    "2015-01-13",
)


class _Calendar:
    def all_dates(self) -> list[str]:
        return list(DATES)

    def is_trading_day(self, day: str) -> bool:
        return day in DATES

    def last_trading_day(self, on_or_before: str) -> str | None:
        earlier = [day for day in DATES if day <= on_or_before]
        return earlier[-1] if earlier else None


class _AllWeather:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def latest_official(self, day: str | None = None) -> dict[str, Any] | None:
        return official.latest_official(self.conn, day)

    def latest_rebalance(self, day: str | None = None) -> dict[str, Any] | None:
        return official.latest_rebalance(self.conn, day)


def _setup(monkeypatch) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    calendar = _Calendar()
    monkeypatch.setattr(today_rebalance, "get_conn", lambda: conn)
    monkeypatch.setattr(today_rebalance, "get_allweather_api", lambda: _AllWeather(conn))
    monkeypatch.setattr(today_rebalance, "get_calendar_api", lambda: calendar)
    monkeypatch.setattr(today_common, "get_calendar_api", lambda: calendar)
    return conn


def _insert_state(conn: sqlite3.Connection, day: str, **overrides: Any) -> None:
    row: dict[str, Any] = {
        "date": day,
        "state_before": "attack",
        "state": "attack",
        "regime": "bull",
        "is_due": 1,
        "is_rebalance": 1,
        "reason": "attack_rotate",
        "last_rebalance_date": day,
        "days_since_rebalance": 5,
        "nav_start": 1.0,
        "nav": 1.1,
        "day_return": 0.01,
        "contribution_sum": 0.01,
        "cash_weight_start": 0.2,
        "cash_weight": 0.2,
        "positions_count": 1,
        "turnover": 0.5,
        "data_status": "ok",
        "data_note": "",
        "rule_version": "allweather-v6",
        "created_at": f"{day} 18:30:00",
    }
    row.update(overrides)
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with conn:
        conn.execute(
            f"INSERT OR REPLACE INTO allweather_state_daily ({cols}) VALUES ({marks})",
            tuple(row.values()),
        )


def _insert_trade(conn: sqlite3.Connection, day: str) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO allweather_trade_ledger "
            "(date, seq, code, name, action, prev_weight, target_weight, delta_weight, "
            " price, price_date, stale, reason) "
            "VALUES (?, 1, '510300', '沪深300ETF', 'sell', 1.0, 0.8, -0.2, 4.1, ?, 0, 'attack_rotate')",
            (day, day),
        )
        conn.execute(
            "INSERT OR REPLACE INTO allweather_position_daily "
            "(date, code, name, sleeve, weight, close, price_date, stale, entry_date) "
            "VALUES (?, '510300', '沪深300ETF', 'attack', 0.8, 4.1, ?, 0, ?)",
            (day, day, day),
        )
        conn.execute(
            "INSERT OR REPLACE INTO allweather_pnl_daily "
            "(date, code, name, sleeve, weight_start, close_start, close_end, "
            " day_return, contribution, stale) "
            "VALUES (?, '510300', '沪深300ETF', 'attack', 1.0, 4.0, 4.1, 0.025, 0.025, 0)",
            (day,),
        )


def _preview_payload(
    day: str,
    *,
    is_due: bool,
    is_rebalance: bool,
    reason: str,
) -> dict[str, Any]:
    return {
        "status": "ok",
        "engine_rule_version": "allweather-v6",
        "date": day,
        "facts_mode": "preview",
        "is_due": is_due,
        "is_rebalance": is_rebalance,
        "reason": reason,
        "reason_text": reason_text(reason),
        "state_before": "attack",
        "state": "attack",
        "regime": "bull",
        "nav": 1.1,
        "day_return": 0.01,
        "contribution_sum": 0.01,
        "cash_weight_start": 0.2,
        "cash_weight": 0.2,
        "turnover": 0.5,
        "trades": [
            {
                "seq": 1,
                "code": "510300",
                "name": "沪深300ETF",
                "action": "sell",
                "prev_weight": 1.0,
                "target_weight": 0.8,
                "delta_weight": -0.2,
                "price": 4.1,
                "price_date": day,
                "stale": False,
                "reason": reason,
                "reason_text": reason_text(reason),
                "day_return": 0.01,
            }
        ],
        "positions": [
            {
                "code": "510300",
                "name": "沪深300ETF",
                "sleeve": "attack",
                "weight": 0.8,
                "close": 4.1,
                "price_date": day,
                "entry_date": day,
                "stale": False,
                "day_return": 0.01,
            }
        ],
        "pnl": [
            {
                "code": "510300",
                "name": "沪深300ETF",
                "sleeve": "attack",
                "weight_start": 1.0,
                "close_start": 4.0,
                "close_end": 4.1,
                "day_return": 0.025,
                "contribution": 0.025,
                "stale": False,
            }
        ],
        "warnings": [],
        "generated_at": f"{day} 10:00:15",
    }


def _save_preview(conn: sqlite3.Connection, day: str, payload: dict[str, Any]) -> None:
    save_snapshot(conn, "allweather_preview", day, f"{day} 10:00:15", payload)


def test_simulated_today_window_phases(monkeypatch) -> None:
    conn = _setup(monkeypatch)
    day = "2015-01-12"
    _save_preview(
        conn,
        day,
        _preview_payload(day, is_due=True, is_rebalance=True, reason="attack_rotate"),
    )
    phases = {
        datetime(2015, 1, 12, 10, 0): "pre_window",
        datetime(2015, 1, 12, 14, 29): "pre_window",
        datetime(2015, 1, 12, 14, 30): "execution_window",
        datetime(2015, 1, 12, 14, 59): "execution_window",
        datetime(2015, 1, 12, 15, 0): "closed_waiting",
        datetime(2015, 1, 12, 18, 0): "closed_waiting",
    }
    for moment, expected_phase in phases.items():
        section = today_rebalance.rebalance(now=moment)
        assert section["source"] == "preview"
        assert section["data"]["mode"] == "simulated_today"
        assert section["data"]["window"]["phase"] == expected_phase
        assert section["data"]["rebalance_kind"] == "scheduled"
        assert section["data"]["is_today"] is True
        assert section["data"]["trade_count"] == 1
        assert section["data"]["trades"][0]["code"] == "510300"
        assert section["data"]["pnl"][0]["code"] == "510300"
        assert section["data"]["contribution_sum"] == 0.01
    # 读接口不写正式表
    assert conn.execute("SELECT COUNT(*) FROM allweather_state_daily").fetchone()[0] == 0
    conn.close()


def test_official_today_wins_after_settlement(monkeypatch) -> None:
    conn = _setup(monkeypatch)
    day = "2015-01-12"
    _save_preview(
        conn,
        day,
        _preview_payload(day, is_due=True, is_rebalance=True, reason="attack_rotate"),
    )
    _insert_state(conn, day)
    _insert_trade(conn, day)
    section = today_rebalance.rebalance(now=datetime(2015, 1, 12, 20, 0))
    assert section["source"] == "official"
    assert section["data"]["mode"] == "official_today"
    assert section["data"]["window"]["phase"] == "settled"
    assert section["data"]["date"] == day
    assert section["data"]["is_today"] is True
    assert section["data"]["is_rebalance"] is True
    assert section["data"]["rebalance_kind"] == "scheduled"
    assert section["data"]["trade_count"] == 1
    assert section["data"]["positions"][0]["code"] == "510300"
    assert section["data"]["pnl"][0]["code"] == "510300"
    conn.close()


def test_planned_today_without_preview_uses_calendar_window(monkeypatch) -> None:
    conn = _setup(monkeypatch)
    early = today_rebalance.rebalance(now=datetime(2015, 1, 9, 10, 0))
    assert early["source"] == "calendar"
    assert early["data"]["mode"] == "planned_today"
    assert early["data"]["date"] == "2015-01-09"
    assert early["data"]["is_due"] is True
    assert early["data"]["is_rebalance"] is False
    assert early["data"]["window"]["phase"] == "pre_window"
    assert early["data"]["trade_count"] == 0
    late = today_rebalance.rebalance(now=datetime(2015, 1, 9, 14, 30))
    assert late["data"]["window"]["phase"] == "execution_window"
    assert late["data"]["window"]["start"] == "14:30"
    assert late["data"]["window"]["end"] == "15:00"
    conn.close()


def test_blocked_preview_is_planned_today(monkeypatch) -> None:
    conn = _setup(monkeypatch)
    day = "2015-01-12"
    _save_preview(
        conn,
        day,
        _preview_payload(
            day,
            is_due=True,
            is_rebalance=False,
            reason="blocked_attack_ranking_empty",
        ),
    )
    section = today_rebalance.rebalance(now=datetime(2015, 1, 12, 10, 0))
    assert section["source"] == "preview"
    assert section["data"]["mode"] == "planned_today"
    assert section["data"]["is_due"] is True
    assert section["data"]["is_rebalance"] is False
    assert section["data"]["reason"] == "blocked_attack_ranking_empty"
    assert section["data"]["window"]["phase"] == "pre_window"
    conn.close()


def test_non_node_defense_switch_is_simulated_today(monkeypatch) -> None:
    conn = _setup(monkeypatch)
    day = "2015-01-06"
    _save_preview(
        conn,
        day,
        _preview_payload(day, is_due=False, is_rebalance=True, reason="defense_enter"),
    )
    section = today_rebalance.rebalance(now=datetime(2015, 1, 6, 10, 0))
    assert section["data"]["mode"] == "simulated_today"
    assert section["data"]["rebalance_kind"] == "defense_switch"
    assert section["data"]["is_due"] is False
    assert "is_rebalance_day" not in section
    assert section["data"]["window"]["phase"] == "pre_window"
    conn.close()


def test_latest_official_rebalance_and_empty_history(monkeypatch) -> None:
    conn = _setup(monkeypatch)
    empty = today_rebalance.rebalance(now=datetime(2015, 1, 6, 10, 0))
    assert empty["source"] == "none"
    assert empty["data"]["mode"] == "empty"
    assert empty["data"]["window"]["phase"] == "not_rebalance_day"

    rebalance_day = "2015-01-12"
    _insert_state(conn, rebalance_day)
    _insert_trade(conn, rebalance_day)
    section = today_rebalance.rebalance(now=datetime(2015, 1, 13, 10, 0))
    assert section["source"] == "official"
    assert section["data"]["mode"] == "latest_official"
    assert section["data"]["date"] == rebalance_day
    assert section["data"]["is_today"] is False
    assert section["data"]["window"]["phase"] == "not_rebalance_day"
    assert section["data"]["trade_count"] == 1
    assert section["data"]["rebalance_kind"] == "scheduled"
    conn.close()
