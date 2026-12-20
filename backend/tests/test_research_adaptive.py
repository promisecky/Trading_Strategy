"""冻结组合的状态、信号交接、数据时点及仓位边界。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta

import pytest

from portfolio.analysis.research.adaptive import (
    BOTH,
    DAILY_RULE,
    FLEX,
    TRAIL,
    WEAK,
    Regime,
    apply_rules,
    market_states,
)

STRONG = Regime(False, False, True)
BELOW = Regime(True, False, False)
WEAK_STATE = Regime(True, True, False)


def _series(prices: list[float]) -> list[dict]:
    return [{"date": (date(2023, 1, 1) + timedelta(days=i)).isoformat(), "close": p} for i, p in enumerate(prices)]


def _pair(bars: list[dict], buy: int, sell: int) -> list[dict]:
    return [
        {"date": bars[i]["date"], "price": bars[i]["close"], "action": action, "reason": action}
        for i, action in ((buy, "BUY"), (sell, "SELL"))
    ]


def test_market_direction_is_causal_and_requires_both_conditions() -> None:
    bars = _series([float(i) for i in range(1, 81)] + [1.0])
    states = market_states(bars)
    assert not states[bars[78]["date"]].strong
    assert states[bars[79]["date"]] == STRONG
    assert states[bars[80]["date"]] == BELOW
    assert market_states(bars[:-1]) == {b["date"]: states[b["date"]] for b in bars[:-1]}
    falling = _series([float(i) for i in range(100, 20, -1)])
    assert market_states(falling)[falling[-1]["date"]] == WEAK_STATE


def test_market_half_applies_only_to_entries_and_cannot_mutate_shared_orders() -> None:
    bars = _series([100.0] * 64)
    orders = _pair(bars, 60, 61) + _pair(bars, 62, 63)
    before = deepcopy(orders)
    state = {b["date"]: WEAK_STATE for b in bars}
    state[bars[62]["date"]] = STRONG
    for rule in (WEAK, BOTH, FLEX):
        result = apply_rules(bars, orders, [], state, rule, 0.3)
        assert [t["weight"] for t in result if t["action"] == "BUY"] == [0.5, 1.0]
    assert orders == before
    assert apply_rules(bars, orders, [], state, DAILY_RULE, 0.3)[0]["weight"] == 1


def test_trailing_exit_at_exact_boundary_skips_later_duplicate_sell() -> None:
    bars = _series([100.0] * 61 + [110.0, 99.0, 98.0, 108.0, 120.0, 115.0])
    state = {b["date"]: BELOW for b in bars}
    orders = _pair(bars, 60, 64) + _pair(bars, 65, 66)
    result = apply_rules(bars, orders, [], state, TRAIL, 0.3)
    assert [r["date"] for r in result] == [bars[i]["date"] for i in (60, 62, 65, 66)]
    assert result[:2] == apply_rules(bars[:63], orders[:1], [], state, TRAIL, 0.3)
    assert [t["date"] for t in apply_rules(bars, orders, [], state, DAILY_RULE, 0.3)] == [t["date"] for t in orders]


def test_extra_position_can_transfer_to_primary_without_duplicate_orders() -> None:
    bars = _series([100.0] * 70)
    state = {b["date"]: STRONG for b in bars}
    primary = _pair(bars, 61, 64)
    extra = _pair(bars, 60, 62) + _pair(bars, 64, 66)
    result = apply_rules(bars, primary, extra, state, FLEX, 0.3)
    assert [o["date"] for o in result] == [bars[i]["date"] for i in (60, 64)]
    state[bars[60]["date"]] = BELOW
    result = apply_rules(bars, primary, extra, state, FLEX, 0.3)
    assert [o["date"] for o in result] == [bars[i]["date"] for i in (61, 64)]


def test_budget_uses_only_signal_day_and_earlier_returns() -> None:
    bars = _series([100.0] * 60 + [120.0, 1.0, 200.0])
    primary = _pair(bars, 60, 62)
    state = {b["date"]: STRONG for b in bars}
    output = apply_rules(bars, primary, [], state, DAILY_RULE, 0.30)
    # 一个 20% 的非零收益和 59 个零收益，样本标准差等于 0.2 / sqrt(60)。
    assert output[0]["weight"] == pytest.approx(0.30 / (0.2 * (243 / 60) ** 0.5))
    assert [output[0]] == apply_rules(bars[:61], primary[:1], [], state, DAILY_RULE, 0.30)
    with pytest.raises(ValueError):
        apply_rules(bars, primary, [], state, "unknown", 0.30)
