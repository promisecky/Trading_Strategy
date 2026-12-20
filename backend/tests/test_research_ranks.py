"""独立分位校验的时间与并列值边界。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from portfolio.analysis.research.ranks import audit_ranks


def _data() -> tuple[list[dict], list[dict]]:
    # 63 个预热点。最后一个观测成交额回落，但五日均值仍与前一天并列最高。
    raw = [
        {"date": (date(2025, 1, 1) + timedelta(days=i)).isoformat(), "turnover": 10.0, "margin": 2.0} for i in range(65)
    ]
    raw[63]["turnover"] = 20.0
    raw[64]["margin"] = 1.0
    market = [
        {"date": raw[63]["date"], "tp": 99.2, "mp": 50.0},
        {"date": raw[64]["date"], "tp": 98.3, "mp": 0.8},
    ]
    return raw, market


def test_ranks_are_causal_and_use_midrank_and_moving_average() -> None:
    raw, market = _data()
    assert audit_ranks(raw, market) == 4
    assert audit_ranks(raw[:-1], market[:-1]) == 2
    raw[-1]["margin"] = 3.0
    with pytest.raises(ValueError, match="复算不符"):
        audit_ranks(raw, market)


def test_ranks_require_aligned_dates_and_complete_warmup() -> None:
    raw, market = _data()
    with pytest.raises(ValueError, match="预热"):
        audit_ranks(raw[1:], market)
    with pytest.raises(ValueError, match="日历"):
        audit_ranks(raw[:-1], market)
    raw[-1]["margin"] = float("nan")
    with pytest.raises(ValueError, match="不合法"):
        audit_ranks(raw, market)
