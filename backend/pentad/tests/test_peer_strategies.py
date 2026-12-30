"""伴生策略（纯进攻 / 纯防守 / 牛攻熊空）：强制/实际状态、存储与记录页读模型测试。"""

from __future__ import annotations

import math
import sqlite3

from pentad.composition import ensure_schemas
from pentad.core.contracts import TREASURY_CODE
from pentad.finance.allweather.data.store import (
    ATTACK_CASH,
    PURE_ATTACK,
    PURE_DEFENSE,
    delete_strategy_range,
    history_revision,
    load_strategy_checkpoint,
    save_strategy_results,
)
from pentad.finance.allweather.engine.models import (
    AttackDay,
    AttackRank,
    DayFacts,
    DefenseCandidate,
    DefenseDay,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.runtime.peers import step_peer_day

CALENDAR = ("2015-01-05",)
CALENDAR_5 = (
    "2015-01-05",
    "2015-01-06",
    "2015-01-07",
    "2015-01-08",
    "2015-01-09",
)


def _day_facts(
    *,
    risk_condition: bool,
    day: str = "2015-01-05",
    calendar: tuple[str, ...] = CALENDAR,
    up_ratio_ma10: float | None = None,
) -> DayFacts:
    attack_ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    defense = (
        DefenseCandidate("D1", 1, "D1", 1.0, True, vol=0.20),
        DefenseCandidate("D2", 2, "D2", 0.9, True, vol=0.30),
    )
    codes = [row.code for row in attack_ranks] + ["D1", "D2", TREASURY_CODE]
    return DayFacts(
        date=day,
        calendar=calendar,
        macro=MacroDay(
            date=day,
            risk_condition=risk_condition,
            breadth60=0.20 if risk_condition else 0.80,
            breadth_threshold=0.30,
            up_ratio_ma10=(
                up_ratio_ma10 if up_ratio_ma10 is not None else (0.50 if risk_condition else 0.60)
            ),
            hs300_close=4000.0,
            hs300_ma250=4200.0 if risk_condition else 3800.0,
            hs300_below_ma250=risk_condition,
        ),
        attack=AttackDay(day, "ok", attack_ranks, day),
        defense=DefenseDay(day, "ok", defense, day),
        quotes={code: Quote(code, 1.0, day, False) for code in codes},
        names={code: code for code in codes},
        overlay_vol20=0.10,
    )


def test_pure_attack_forces_bull_even_in_actual_bear_macro() -> None:
    result, state = step_peer_day(initial_state(), _day_facts(risk_condition=True), PURE_ATTACK)
    assert result.state == "attack"
    assert result.reason == "initial_buy"
    assert result.is_rebalance is True
    assert state.state == "attack"
    # 展示回实际宏观，但策略仍按强制牛市决策
    assert result.macro is not None and result.macro.risk_condition is True
    assert result.regime == "bear"
    assert math.isclose(sum(row.weight for row in result.positions), 1.0, abs_tol=1e-8)


def test_pure_defense_forces_bear_even_in_actual_bull_macro() -> None:
    result, state = step_peer_day(initial_state(), _day_facts(risk_condition=False), PURE_DEFENSE)
    assert result.state == "defense"
    assert result.reason == "initial_buy"
    assert result.is_rebalance is True
    assert state.state == "defense"
    assert result.macro is not None and result.macro.risk_condition is False
    assert result.regime == "bull"
    codes = {row.code for row in result.positions}
    assert {"D1", "D2", TREASURY_CODE}.issubset(codes)


def test_attack_cash_exits_to_cash_in_bear_and_reenters_in_bull_on_entry_day() -> None:
    # 2015-01-05 锚点（偶数允许日）牛市建仓。
    day1, state = step_peer_day(
        initial_state(),
        _day_facts(day="2015-01-05", calendar=CALENDAR_5, risk_condition=False),
        ATTACK_CASH,
    )
    assert day1.state == "attack"
    assert day1.reason == "initial_buy"
    assert day1.is_rebalance is True
    assert {row.code for row in day1.positions} == {f"C{i}" for i in range(1, 6)}

    # 2015-01-06 转熊，即使 up_ratio_ma10=30% 处于恐慌区也按裸危险象限判熊并立即清仓。
    day2, state = step_peer_day(
        state,
        _day_facts(
            day="2015-01-06",
            calendar=CALENDAR_5,
            risk_condition=True,
            up_ratio_ma10=0.30,
        ),
        ATTACK_CASH,
    )
    assert day2.state == "cash"
    assert day2.reason == "cash_enter"
    assert day2.is_rebalance is True
    assert day2.positions == ()
    assert math.isclose(day2.cash_weight, 1.0, abs_tol=1e-8)
    assert day2.regime == "bear"
    # 展示回实际宏观字段（含真实 up_ratio_ma10），而不是决策时置空的副本。
    assert day2.macro is not None and day2.macro.up_ratio_ma10 == 0.30

    # 2015-01-07 是偶数允许日，但熊市空仓优先，不建仓。
    day3, state = step_peer_day(
        state,
        _day_facts(
            day="2015-01-07",
            calendar=CALENDAR_5,
            risk_condition=True,
            up_ratio_ma10=0.30,
        ),
        ATTACK_CASH,
    )
    assert day3.state == "cash"
    assert day3.reason == "bear_cash_hold"
    assert day3.is_rebalance is False

    # 2015-01-08 转牛但非偶数允许日，继续空仓等待。
    day4, state = step_peer_day(
        state,
        _day_facts(day="2015-01-08", calendar=CALENDAR_5, risk_condition=False),
        ATTACK_CASH,
    )
    assert day4.state == "cash"
    assert day4.reason == "initial_hold"
    assert day4.is_rebalance is False

    # 2015-01-09 偶数允许日且轮动节点，重新进入进攻。
    day5, state = step_peer_day(
        state,
        _day_facts(day="2015-01-09", calendar=CALENDAR_5, risk_condition=False),
        ATTACK_CASH,
    )
    assert day5.state == "attack"
    assert day5.reason == "initial_buy"
    assert day5.is_rebalance is True
    assert {row.code for row in day5.positions} == {f"C{i}" for i in range(1, 6)}
    assert state.state == "attack"


def test_peer_store_roundtrip_and_history_revision() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    initial_rev = history_revision(conn)
    result, _ = step_peer_day(initial_state(), _day_facts(risk_condition=False), PURE_ATTACK)
    save_strategy_results(conn, PURE_ATTACK, [result], "allweather-v8")
    row = conn.execute(
        "SELECT strategy, date, state, nav, rule_version FROM strategy_state_daily"
    ).fetchone()
    assert (row["strategy"], row["date"], row["state"], row["rule_version"]) == (
        PURE_ATTACK,
        "2015-01-05",
        "attack",
        "allweather-v8",
    )
    checkpoint = load_strategy_checkpoint(conn, PURE_ATTACK, "2015-01-06")
    assert checkpoint is not None and checkpoint.date == "2015-01-05"
    assert checkpoint.state == "attack"
    assert {h.code for h in checkpoint.holdings} == {f"C{i}" for i in range(1, 6)}
    assert history_revision(conn) == initial_rev
    delete_strategy_range(conn, PURE_ATTACK, "2015-01-05", "2015-01-05")
    remaining = conn.execute(
        "SELECT COUNT(*) FROM strategy_state_daily WHERE strategy=?", (PURE_ATTACK,)
    ).fetchone()[0]
    assert remaining == 0
    conn.close()


def test_records_overview_attaches_peer_navs_and_strategy_series() -> None:
    from pentad.application.queries.records import RecordsQueries
    from pentad.composition import build_readers
    from pentad.core.db import get_conn

    ensure_schemas()
    conn = get_conn()
    with conn:
        for day, nav, attack_nav, defense_nav, attack_cash_nav in (
            ("2024-03-01", 1.00, 1.00, 1.00, 1.00),
            ("2024-03-04", 1.02, 1.05, 1.001, 1.03),
        ):
            conn.execute(
                "INSERT OR REPLACE INTO allweather_state_daily "
                "(date, state_before, state, reason, nav, rule_version, created_at) "
                "VALUES (?, 'attack', 'attack', 'attack_hold', ?, 'test', '2024-03-04 18:30:00')",
                (day, nav),
            )
            for strategy, value in (
                (PURE_ATTACK, attack_nav),
                (PURE_DEFENSE, defense_nav),
                (ATTACK_CASH, attack_cash_nav),
            ):
                conn.execute(
                    "INSERT OR REPLACE INTO strategy_state_daily "
                    "(strategy, date, state_before, state, reason, nav, rule_version, created_at) "
                    "VALUES (?, ?, 'attack', 'attack', 'attack_hold', ?, 'test', '2024-03-04 18:30:00')",
                    (strategy, day, value),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO strategy_pnl_daily "
                    "(strategy, date, code, name, sleeve, weight_start, contribution) "
                    "VALUES (?, ?, '519300', '测试ETF', 'attack', 0.2, 0.001)",
                    (strategy, day),
                )
    data = RecordsQueries(build_readers()).overview("2024-03-01", "2024-03-04")
    assert data["count"] == 2
    assert abs(data["rows"][0]["pure_attack_nav"] - 1.0) < 1e-9
    assert abs(data["rows"][1]["pure_attack_nav"] - 1.05) < 1e-9
    assert abs(data["rows"][1]["pure_defense_nav"] - 1.001) < 1e-9
    assert abs(data["rows"][1]["attack_cash_nav"] - 1.03) < 1e-9
    assert abs(data["rows"][1]["drawdown"]) < 1e-9

    attack = RecordsQueries(build_readers()).strategy_overview(PURE_ATTACK, "2024-03-01", "2024-03-04")
    assert attack["count"] == 2
    assert abs(attack["rows"][1]["nav"] / attack["start_nav"] - 1.05) < 1e-9
    assert len(attack["rows"][0]["pnl"]) == 1
    assert attack["rows"][0]["pnl"][0]["code"] == "519300"
    attack_cash = RecordsQueries(build_readers()).strategy_overview(ATTACK_CASH, "2024-03-01", "2024-03-04")
    assert attack_cash["count"] == 2
    assert abs(attack_cash["rows"][1]["nav"] / attack_cash["start_nav"] - 1.03) < 1e-9
    assert attack_cash["rows"][0]["pnl"][0]["code"] == "519300"
    try:
        RecordsQueries(build_readers()).strategy_overview("bad", "2024-03-01", "2024-03-04")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("invalid strategy should raise ValueError")
