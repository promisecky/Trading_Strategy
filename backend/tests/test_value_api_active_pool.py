"""价值回归 /active_pool 端点对抗性测试: 活跃池卡片成员/冻结门/缓存失效。

背景: 页面股票池页签双视图(预览池每日重判 vs 活跃池季度冻结), 活跃池卡片成员=
回测末日生效池(final.pool), gates 为冻结日 as-of 快照 — 与预览池(latest_pool)独立。
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

import value.api as vapi

# 130 个连续日: bias 需 MA120 暖机, 短序列出 None 会掩盖"指标=最新日"断言
DATES = [(date(2023, 9, 1) + timedelta(days=i)).isoformat() for i in range(130)]


def _kl(base: float):
    return {
        d: {
            "open": base + i * 0.01,
            "close": base + i * 0.01,
            "high": base + i * 0.01,
            "low": base + i * 0.01,
            "aopen": base + i * 0.01,
            "aclose": base + i * 0.01,
            "ahigh": base + i * 0.01,
            "alow": base + i * 0.01,
        }
        for i, d in enumerate(DATES)
    }


FAKE_INPUTS = {
    "dates": DATES,
    "kline": {"600000": _kl(10.0), "600001": _kl(5.0)},
    "snapshots": {
        "600000": {"name": "甲", "industry": "银行", "total_shares_yi": 10.0, "dividends": [], "roes": []},
        "600001": {"name": "乙", "industry": "食品", "total_shares_yi": 8.0, "dividends": [], "roes": []},
    },
    "pe": {"600000": {DATES[-1]: 8.0}, "600001": {DATES[-1]: 12.0}},
}
FROZEN_GATES = [{"gate": "大盘股", "passed": True, "reason": "冻结日 as-of"}]
FAKE_STATE = {
    "ready": True,
    "final": {
        "positions": {},
        # 活跃池含 600001(预览池没有它): 验证活跃池视图不依赖 latest_pool
        "pool": [{"code": "600001", "name": "乙", "industry": "食品", "gates": FROZEN_GATES}],
    },
    "pool_rebuilds": [{"date": "2024-01-02", "codes": ["600001"]}],
}


@pytest.fixture()
def patched(monkeypatch):
    monkeypatch.setattr(vapi, "_inputs", lambda: FAKE_INPUTS)
    monkeypatch.setattr(vapi, "_live_state", lambda *a, **k: FAKE_STATE)
    monkeypatch.setattr(vapi.store, "latest_pool", lambda: ("2024-01-04", [{"code": "600000", "gates": []}]))
    monkeypatch.setattr(vapi.store, "codes_missing_hl", list)
    vapi._POOL_CACHE.update(ts=0.0, data=None)
    vapi._ACTIVE_POOL_CACHE.update(ts=0.0, data=None)
    yield
    vapi._POOL_CACHE.update(ts=0.0, data=None)
    vapi._ACTIVE_POOL_CACHE.update(ts=0.0, data=None)


def test_active_pool_cards_come_from_final_pool_not_preview(patched):
    out = vapi.value_active_pool()
    assert out["rebuild_date"] == "2024-01-02"
    assert [c["code"] for c in out["cards"]] == ["600001"]  # 活跃池成员, 非预览池的 600000
    assert out["cards"][0]["gates"] == FROZEN_GATES  # 门=冻结日快照(入池理由)
    assert out["cards"][0]["bias"] is not None  # 指标=最新日(130 日序列过 MA120 暖机)
    assert out["cards"][0]["price"] == pytest.approx(5.0 + 129 * 0.01)


def test_preview_pool_still_uses_latest_pool(patched):
    out = vapi.value_pool()
    assert out["rebuild_date"] == "2024-01-04"
    assert [c["code"] for c in out["cards"]] == ["600000"]
    assert out["cards"][0]["in_active_pool"] is False  # 预览成员不在活跃池 → 前端标"仅预览"


def test_active_pool_cache_invalidated_with_data_tasks(patched):
    vapi.value_active_pool()
    assert vapi._ACTIVE_POOL_CACHE["data"] is not None
    vapi._invalidate()  # 数据任务完成后的主动失效必须覆盖新缓存
    assert vapi._ACTIVE_POOL_CACHE["ts"] == 0.0 and vapi._ACTIVE_POOL_CACHE["data"] is None


def test_active_pool_not_ready_raises(patched, monkeypatch):
    monkeypatch.setattr(vapi, "_live_state", lambda *a, **k: {"ready": False})
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        vapi.value_active_pool()
