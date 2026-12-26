"""S6.4.0 日历：6 日轮动（偏移 4）+ 偶数日允许建仓/转攻，节点不随防御切换滚动。"""

from __future__ import annotations

from pentad.finance.allweather.engine.calendar import (
    is_entry_node,
    is_rebalance_node,
    next_entry_node,
    next_rebalance_node,
)
from pentad.finance.allweather.engine.models import (
    ATTACK,
    BEAR,
    BULL,
    CASH,
    DEFENSE,
    AttackDay,
    AttackRank,
    DayFacts,
    Decision,
    EngineState,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.engine.step import decide_day, step_day

CALENDAR = (
    "2015-01-05",
    "2015-01-06",
    "2015-01-07",
    "2015-01-08",
    "2015-01-09",
    "2015-01-12",
    "2015-01-13",
    "2015-01-14",
    "2015-01-15",
    "2015-01-16",
    "2015-01-19",
    "2015-01-20",
    "2015-01-21",
)


def _state(state: str, last_rebalance: str | None = None) -> EngineState:
    return EngineState(
        date=None,
        state=state,
        holdings=(),
        cash_weight=1.0,
        nav=1.0,
        last_rebalance_date=last_rebalance,
        segment_start_date=last_rebalance,
        segment_start_nav=1.0,
    )


def test_rebalance_nodes_are_six_day_grid_with_offset_four() -> None:
    # idx-start=4 (2015-01-09)、10 (2015-01-19) 是轮动节点；锚点当天不是。
    assert is_rebalance_node(CALENDAR, "2015-01-05") is False
    assert is_rebalance_node(CALENDAR, "2015-01-09") is True
    assert is_rebalance_node(CALENDAR, "2015-01-12") is False
    assert is_rebalance_node(CALENDAR, "2015-01-19") is True


def test_next_rebalance_node_is_strictly_future() -> None:
    assert next_rebalance_node(CALENDAR, "2015-01-05") == "2015-01-09"
    assert next_rebalance_node(CALENDAR, "2015-01-06") == "2015-01-09"
    assert next_rebalance_node(CALENDAR, "2015-01-09") == "2015-01-19"
    assert next_rebalance_node(CALENDAR, "2015-01-19") is None
    assert next_rebalance_node(CALENDAR, "2015-01-21") is None
    assert next_rebalance_node(CALENDAR, "2015-01-02") is None
    assert next_rebalance_node(CALENDAR, "2015-01-06", anchor="2014-01-01") is None


def test_entry_nodes_are_even_days_from_anchor() -> None:
    assert is_entry_node(CALENDAR, "2015-01-05") is True
    assert is_entry_node(CALENDAR, "2015-01-06") is False
    assert is_entry_node(CALENDAR, "2015-01-07") is True
    assert is_entry_node(CALENDAR, "2015-01-09") is True
    assert next_entry_node(CALENDAR, "2015-01-05") == "2015-01-07"
    assert next_entry_node(CALENDAR, "2015-01-07") == "2015-01-09"
    assert next_entry_node(CALENDAR, "2015-01-09") == "2015-01-13"


def test_cash_waits_for_entry_day_before_initial_buy() -> None:
    cash = initial_state()

    assert decide_day(cash, BULL, False, False) == Decision(CASH, False, "initial_hold")
    assert decide_day(cash, BULL, True, False) == Decision(CASH, False, "initial_hold")
    assert decide_day(cash, BULL, False, True) == Decision(ATTACK, True, "initial_buy")
    assert decide_day(cash, BEAR, True, True) == Decision(DEFENSE, True, "initial_buy")
    # attack_cash：熊市现金优先，不因偶数日建仓。
    assert decide_day(cash, BEAR, True, True, bear_target=CASH) == Decision(
        CASH, False, "bear_cash_hold"
    )


def test_defense_switch_is_immediate_and_nodes_do_not_shift() -> None:
    attack = _state(ATTACK, "2015-01-06")
    defense = _state(DEFENSE, "2015-01-06")

    # 牛转熊立即切换，不受 is_due / allow_entry 限制。
    assert decide_day(attack, BEAR, False, False) == Decision(DEFENSE, True, "defense_enter")
    assert decide_day(attack, BEAR, False, True) == Decision(DEFENSE, True, "defense_enter")
    assert decide_day(attack, BEAR, True, True) == Decision(DEFENSE, True, "defense_enter")
    # 同状态轮动只看 6 日轮动节点。
    assert decide_day(attack, BULL, False, False) == Decision(ATTACK, False, "attack_hold")
    assert decide_day(attack, BULL, False, True) == Decision(ATTACK, False, "attack_hold")
    assert decide_day(attack, BULL, True, True) == Decision(ATTACK, True, "attack_rotate")
    # 防御转攻只在偶数允许日，不等轮动节点；熊市防御再平衡看轮动节点。
    assert decide_day(defense, BULL, False, False) == Decision(
        DEFENSE, False, "defense_hold_bull"
    )
    assert decide_day(defense, BULL, False, True) == Decision(ATTACK, True, "defense_exit")
    assert decide_day(defense, BEAR, False, False) == Decision(DEFENSE, False, "defense_hold")
    assert decide_day(defense, BEAR, True, True) == Decision(
        DEFENSE, True, "defense_rebalance"
    )


def test_attack_cash_bear_branch() -> None:
    attack = _state(ATTACK, "2015-01-06")
    assert decide_day(attack, BEAR, False, True, bear_target=CASH) == Decision(
        CASH, True, "cash_enter"
    )


def _facts(
    day: str,
    calendar: tuple[str, ...],
    *,
    attack_status: str,
    attack_ranks: tuple[AttackRank, ...] = (),
    quotes: dict[str, Quote] | None = None,
) -> DayFacts:
    return DayFacts(
        date=day,
        calendar=calendar,
        macro=MacroDay(date=day, risk_condition=False),
        attack=AttackDay(day, attack_status, attack_ranks, day),
        defense=None,
        quotes=quotes or {},
        names={},
    )


def test_step_day_holds_cash_until_entry_day_then_buys() -> None:
    hold = step_day(
        initial_state(),
        _facts("2015-01-06", CALENDAR, attack_status="empty"),
    )

    assert hold.state == CASH
    assert hold.is_due is False
    assert hold.is_rebalance is False
    assert hold.reason == "initial_hold"
    assert hold.nav == 1.0

    ranks = tuple(AttackRank(f"CODE{i}", i) for i in range(1, 6))
    quotes = {row.code: Quote(row.code, 1.0, "2015-01-07", False) for row in ranks}
    buy = step_day(
        hold.state_after,
        _facts("2015-01-07", CALENDAR, attack_status="ok", attack_ranks=ranks, quotes=quotes),
    )

    assert buy.state == ATTACK
    assert buy.is_due is False  # 偶数允许日可建仓，但不一定要是 6 日轮动节点
    assert buy.is_rebalance is True
    assert buy.reason == "initial_buy"
    assert {row.code for row in buy.positions} == {row.code for row in ranks}
