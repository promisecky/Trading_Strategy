"""趋势规则时间边界、增量一致性和信号时仓位测试。"""

from __future__ import annotations

from datetime import date, timedelta
from math import sqrt
from statistics import stdev

import pytest

from portfolio.analysis.research.prices import continuous
from portfolio.analysis.research.trend import (
    CHANNEL,
    DAILY_ONLY,
    ENTRY_GATE,
    EXIT_GATE,
    FIXED_HALF,
    SOFT,
    _weekly_flags,
    trend_signals,
    volatility_entries,
)


def _bars(closes: list[float]) -> list[dict]:
    return [
        {
            "date": (date(2023, 12, 25) + timedelta(days=i)).isoformat(),
            "close": close,
            "open": close,
            "high": close + 0.1,
            "low": close - 0.1,
            "volume": 1.0,
        }
        for i, close in enumerate(closes)
    ]


def test_weekly_trend_is_not_visible_during_same_week() -> None:
    seq = _bars([1.0 + i // 7 for i in range(50)])
    seq[41]["close"] = 1000.0
    seq[42]["close"] = 0.01
    flags = _weekly_flags(seq, 2)
    assert not any(flags[:42])  # 2 周均线与 4 周前比较，必须先满 6 周
    assert all(flags[42:49])
    assert _weekly_flags(seq[:43], 2) == flags[:43]


def test_breakout_excludes_today_and_requires_strict_crossing() -> None:
    bars = _bars([10.0] * 20 + [10.1, 10.3, 9.7])
    events = trend_signals(bars, DAILY_ONLY)
    assert [(e["action"], e["date"]) for e in events] == [("BUY", bars[21]["date"]), ("SELL", bars[22]["date"])]
    assert not trend_signals(bars, CHANNEL)


def test_future_distributions_and_prices_cannot_rewrite_trades() -> None:
    bars = _bars([10.0 + (i % 40) * 0.2 + i * 0.01 for i in range(320)])
    cut = 266
    before = continuous(bars[:cut])
    bars[cut]["split"] = 2.0
    for b in bars[cut:]:
        for k in ("high", "low", "open", "close"):
            b[k] /= 2
    after = continuous(bars)
    assert before == after[:cut]
    assert trend_signals(before, CHANNEL)
    for mode in (CHANNEL, DAILY_ONLY, ENTRY_GATE, EXIT_GATE, FIXED_HALF, SOFT):
        prefix = trend_signals(before, mode)
        assert prefix == [t for t in trend_signals(after, mode) if t["date"] < bars[cut]["date"]]


def test_size_excludes_execution_day_and_preserves_inputs() -> None:
    closes = [10.0 + (i % 2) for i in range(61)] + [900.0, 1.0]
    seq = _bars(closes)
    raw = [{"date": seq[60]["date"], "action": "BUY"}, {"date": seq[61]["date"], "action": "SELL"}]
    expected = 0.2 / (sqrt(243) * stdev(b / a - 1 for a, b in zip(closes[:60], closes[1:61])))
    sized = volatility_entries(seq, 0.2, raw)
    assert sized[0]["weight"] == pytest.approx(expected)
    assert "weight" not in raw[0]
    assert volatility_entries(seq[:61], 0.2, raw[:1]) == sized[:1]


def test_incomplete_warmup_ignores_both_legs() -> None:
    seq = _bars([10.0] * 70)
    raw = [{"date": seq[i]["date"], "action": action} for i, action in [(59, "BUY"), (60, "SELL"), (61, "BUY")]]
    assert volatility_entries(seq, 0.2, raw) == [{**raw[2], "weight": 1.0}]
    with pytest.raises(ValueError):
        volatility_entries(seq, -1, raw)
