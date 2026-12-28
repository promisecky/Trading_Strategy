"""盘中快照：统一 60 秒周期内同一批行情供宏观、排名与策略 preview 共用。"""

from __future__ import annotations

from datetime import datetime

import pentad.application.commands.snapshot as snapshot_mod
from pentad.finance.allweather.runtime.preview import PreviewRequest


class _Calendar:
    def is_trading_day(self, day: str) -> bool:
        return True


class _Market:
    def __init__(self, quotes: dict) -> None:
        self._quotes = quotes
        self.calls = 0

    def active_codes(self) -> list[str]:
        return ["510300", "511010"]

    def quotes(self, codes, timeout: float = 8.0) -> dict:
        self.calls += 1
        return self._quotes


class _Preview:
    status = "ok"

    def to_dict(self) -> dict:
        return {"status": "ok"}


class _AllWeather:
    def __init__(self) -> None:
        self.requests: list[PreviewRequest] = []

    def preview(self, request: PreviewRequest) -> _Preview:
        self.requests.append(request)
        return _Preview()


def test_snapshot_uses_one_quote_batch_for_macro_rankings_and_preview(monkeypatch) -> None:
    quotes = {
        "510300": {"price": 4.2, "time": "2026-12-18 10:00:04"},
        "511010": {"price": 101.0, "time": "2026-12-18 10:00:01"},
        "000300": {"price": 4010.0, "time": "2026-12-18 10:00:03"},
        "999999": {"price": 1.0, "time": "2026-12-17 15:00:00"},
    }
    macro = {
        "trade_date": "2026-12-18",
        "quote_as_of": "2026-12-18 10:00:04",
        "live": True,
        "breadth60": 0.5,
        "hs300": {"price": 4010.0, "pct": 0.01},
    }
    computed: list[dict] = []
    ranked: list[tuple] = []
    saved: list[tuple] = []

    monkeypatch.setattr(snapshot_mod, "get_conn", lambda: object())

    def fake_compute(conn, *, now, force, quotes):
        computed.append({"now": now, "force": force, "quotes": quotes})
        return macro

    monkeypatch.setattr(snapshot_mod.intraday, "compute", fake_compute)

    def fake_rankings(conn, day, live_quotes, macro=None):
        ranked.append((day, live_quotes, macro))
        return (
            {"trade_date": day, "rows": [{"code": "510300"}]},
            {"trade_date": day, "rows": [{"code": "511010"}]},
        )

    monkeypatch.setattr(snapshot_mod, "build_intraday_rankings", fake_rankings)

    def fake_save(conn, kind, trade_date, snapshot_at, payload):
        saved.append((kind, trade_date, snapshot_at, payload))

    monkeypatch.setattr(snapshot_mod, "save_snapshot", fake_save)

    market = _Market(quotes)
    allweather = _AllWeather()
    use_case = snapshot_mod.CaptureIntradaySnapshot(_Calendar(), market, allweather)
    result = use_case.run(now=datetime(2026, 12, 18, 10, 0, 5))

    assert market.calls == 1
    assert computed[0]["quotes"] is quotes
    assert len(ranked) == 1 and ranked[0][0] == "2026-12-18"
    assert set(ranked[0][1]) == {"510300", "511010", "000300"}
    assert len(allweather.requests) == 4
    assert [request.strategy for request in allweather.requests] == [
        "allweather",
        "pure_attack",
        "pure_defense",
        "attack_cash",
    ]
    for request in allweather.requests:
        assert isinstance(request, PreviewRequest)
        assert request.quotes is not None
        assert request.quotes["510300"].price == 4.2
        assert request.quotes["000300"].price == 4010.0
        assert "999999" not in request.quotes
    assert sorted(item[0] for item in saved) == [
        "allweather_preview",
        "attack_cash_preview",
        "pure_attack_preview",
        "pure_defense_preview",
        "ranking_attack",
        "ranking_defense",
    ]
    assert {item[2] for item in saved} == {"2026-12-18 10:00:04"}
    assert result["as_of"] == "2026-12-18 10:00:04"
    assert result["ranking_updated"] is True
    assert result["pure_attack_status"] == "ok"
    assert result["pure_defense_status"] == "ok"
    assert result["attack_cash_status"] == "ok"
