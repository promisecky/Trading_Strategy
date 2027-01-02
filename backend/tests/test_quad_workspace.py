"""四标的刷新与缺行情回归。"""

import pytest
from fastapi import HTTPException

from quad import api


def test_live_refresh_status_on_cache_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_fingerprint", lambda: "fixed")
    cached = {"fp": "overview|fixed", "ts": api.time.time(), "data": {"refresh": {"running": False}}}
    monkeypatch.setattr(api, "_OV_CACHE", cached)
    monkeypatch.setattr(api, "_REFRESH", {"running": True})
    assert api.overview()["refresh"]["running"]
    api._REFRESH.update(running=False, error="failed")
    assert api.overview()["refresh"]["error"] == "failed"


def test_partial_actions_are_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    def compute(code: str, with_control: bool) -> dict:
        if code == "missing":
            raise HTTPException(404, "missing")
        return {"ready": True, "state": {"guidance": {"action": "BUY"}}}

    monkeypatch.setattr(api, "_fingerprint", lambda: "partial")
    monkeypatch.setattr(api, "_ACT_CACHE", {"fp": None})
    monkeypatch.setattr(api, "_compute", compute)
    monkeypatch.setattr(api, "INSTRUMENTS", [dict(api.INSTRUMENTS[0], code=c) for c in ("ok", "missing")])
    result = api.actions()
    assert result["need_action"] == 1
    assert result["items"][1]["error"] == "missing"
    assert api._ACT_CACHE["fp"] is None
