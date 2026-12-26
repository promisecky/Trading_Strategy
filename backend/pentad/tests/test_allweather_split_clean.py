"""全天候拆分 T+1 命中持仓后立即 clean 换仓的引擎测试。"""

from __future__ import annotations

from pentad.finance.allweather.engine.models import (
    ATTACK,
    AttackDay,
    AttackRank,
    DayFacts,
    EngineState,
    Holding,
    MacroDay,
    Quote,
)
from pentad.finance.allweather.engine.step import step_day

CALENDAR = ("2015-01-05", "2015-01-06")


def _state() -> EngineState:
    holdings = (
        Holding("X", "命中", 0.5, 1.0, "2015-01-05", "2015-01-05"),
        Holding("Y", "持有", 0.5, 1.0, "2015-01-05", "2015-01-05"),
    )
    return EngineState(
        date="2015-01-05",
        state=ATTACK,
        holdings=holdings,
        cash_weight=0.0,
        nav=1.0,
        last_rebalance_date="2015-01-05",
        segment_start_date="2015-01-05",
        segment_start_nav=1.0,
        overlay_exposure=1.0,
    )


def _facts(*, trigger: bool, penalized: frozenset[str]) -> DayFacts:
    ranks = (
        AttackRank("X", 1),
        AttackRank("A", 2),
        AttackRank("B", 3),
        AttackRank("C", 4),
        AttackRank("D", 5),
        AttackRank("E", 6),
    )
    codes = {"X", "Y", "A", "B", "C", "D", "E"}
    return DayFacts(
        date="2015-01-06",
        calendar=CALENDAR,
        macro=MacroDay(date="2015-01-06", risk_condition=False),
        attack=AttackDay("2015-01-06", "ok", ranks, "2015-01-06"),
        defense=None,
        quotes={code: Quote(code, 1.0, "2015-01-06", False) for code in codes},
        names={code: code for code in codes},
        overlay_vol20=0.10,
        split_trigger=trigger,
        split_penalized_codes=penalized,
    )


def test_split_t1_hit_cleans_penalized_holding_and_refills_attack_target() -> None:
    result = step_day(_state(), _facts(trigger=True, penalized=frozenset({"X"})))
    codes = [row.code for row in result.positions]
    assert result.is_rebalance is True
    assert result.reason == "split_clean"
    assert "X" not in codes
    assert set(codes) == {"A", "B", "C", "D", "E"}
    assert {"X", "Y"}.isdisjoint(codes)
    sells = [trade.code for trade in result.trades if trade.action == "sell"]
    assert "X" in sells


def test_split_clean_requires_trigger_and_hit_holding() -> None:
    no_trigger = step_day(
        _state(), _facts(trigger=False, penalized=frozenset({"X"}))
    )
    assert no_trigger.reason == "attack_hold" and no_trigger.is_rebalance is False
    assert {row.code for row in no_trigger.positions} == {"X", "Y"}

    no_hit = step_day(
        _state(), _facts(trigger=True, penalized=frozenset({"Z"}))
    )
    assert no_hit.reason == "attack_hold" and no_hit.is_rebalance is False
    assert {row.code for row in no_hit.positions} == {"X", "Y"}
