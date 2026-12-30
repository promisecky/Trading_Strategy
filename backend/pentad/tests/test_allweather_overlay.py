"""全天候进攻暴露 overlay：波动率信号、渐进步长与引擎账户缩放。"""

from __future__ import annotations

import math

from pentad.finance.allweather.engine.factors.volatility import compute_vol20_series
from pentad.finance.allweather.engine.models import (
    ATTACK,
    AttackDay,
    AttackRank,
    DayFacts,
    EngineState,
    Holding,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.engine.sizing import (
    OVERLAY_FLOOR,
    build_exposure_series,
    step_exposure,
    target_exposure,
)
from pentad.finance.allweather.engine.step import step_day


def test_overlay_target_and_step_caps() -> None:
    assert target_exposure(0.10) == 1.0
    assert target_exposure(None) == 1.0
    assert target_exposure(0.35) == OVERLAY_FLOOR
    assert target_exposure(0.50) == OVERLAY_FLOOR
    assert math.isclose(target_exposure(0.275), 0.6, rel_tol=0, abs_tol=1e-9)
    # 每日最多减 20pp、恢复 10pp。
    assert step_exposure(1.0, 0.50) == 0.8
    assert step_exposure(0.8, 0.50) == 0.6
    assert step_exposure(0.2, 0.10) == 0.3
    assert step_exposure(0.25, 0.10) == 0.35
    assert step_exposure(1.0, None) == 1.0


def test_vol20_series_and_causal_exposure() -> None:
    closes = {f"2026-01-{day:02d}": 100.0 + day * 0.5 for day in range(1, 32)}
    vol_dates, vols = compute_vol20_series(closes)
    assert len(vol_dates) == 31 - 1 - 20 + 1
    assert vol_dates[0] == "2026-01-21"
    dates = sorted(closes)
    exposure = build_exposure_series(dates, vol_dates, vols)
    assert exposure[dates[0]] == 1.0
    # 首日之后暴露均只使用前一日及更早的波动率；单调上涨序列波动率低，保持满仓。
    assert all(value == 1.0 for value in exposure.values())


def _attack_state(exposure: float = 0.8) -> EngineState:
    holdings = (
        Holding("A", "A", 0.4, 1.0, "2015-01-05", "2015-01-05"),
        Holding("B", "B", 0.4, 1.0, "2015-01-05", "2015-01-05"),
    )
    return EngineState(
        date="2015-01-05",
        state=ATTACK,
        holdings=holdings,
        cash_weight=0.2,
        nav=1.0,
        last_rebalance_date="2015-01-05",
        segment_start_date="2015-01-05",
        segment_start_nav=1.0,
        overlay_exposure=exposure,
    )


def test_step_day_scales_initial_attack_target_by_overlay() -> None:
    calendar = ("2015-01-05", "2015-01-06")
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    quotes = {row.code: Quote(row.code, 1.0, "2015-01-05", False) for row in ranks}
    facts = DayFacts(
        date="2015-01-05",
        calendar=calendar,
        macro=MacroDay(date="2015-01-05", risk_condition=False),
        attack=AttackDay("2015-01-05", "ok", ranks, "2015-01-05"),
        defense=None,
        quotes=quotes,
        names={},
        overlay_vol20=0.40,  # target floor 0.20；从初始 1.0 最多减到 0.80
    )
    result = step_day(initial_state(), facts)
    assert result.state == ATTACK
    assert result.reason == "initial_buy"
    assert result.overlay_exposure_start == 1.0
    assert result.overlay_exposure == 0.8
    assert math.isclose(sum(row.weight for row in result.positions), 0.8, abs_tol=1e-8)
    assert math.isclose(result.cash_weight, 0.2, abs_tol=1e-8)


def test_step_day_holds_attack_between_nodes_while_signal_path_updates() -> None:
    calendar = ("2015-01-05", "2015-01-06")
    facts = DayFacts(
        date="2015-01-06",
        calendar=calendar,
        macro=MacroDay(date="2015-01-06", risk_condition=False),
        attack=AttackDay("2015-01-06", "ok", (), "2015-01-06"),
        defense=None,
        quotes={
            "A": Quote("A", 1.1, "2015-01-06", False),
            "B": Quote("B", 1.1, "2015-01-06", False),
        },
        names={"A": "A", "B": "B"},
        overlay_vol20=0.10,  # 低波动目标 1.0；路径从 0.8 恢复到 0.9，但非节点不交易
    )
    result = step_day(_attack_state(0.8), facts)
    assert result.is_rebalance is False
    assert result.reason == "attack_hold"
    assert result.day_return == 0.08  # 盘前 80% 暴露参与 10% 上涨
    assert result.trades == ()
    assert result.overlay_exposure_start == 0.8
    assert result.overlay_exposure == 0.9
    # 5 日节点之间不按路径再平衡：持仓只随价格漂移（80% × 1.1 / 1.08）
    assert math.isclose(sum(row.weight for row in result.positions), 0.81481482, abs_tol=1e-8)
    assert math.isclose(result.cash_weight, 0.18518518, abs_tol=1e-8)

def test_store_persists_and_loads_overlay_exposure() -> None:
    import sqlite3

    from pentad.composition import ensure_schemas
    from pentad.finance.allweather.data.store import load_checkpoint, save_day

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    calendar = ("2015-01-05", "2015-01-06")
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    quotes = {row.code: Quote(row.code, 1.0, "2015-01-05", False) for row in ranks}
    facts = DayFacts(
        date="2015-01-05",
        calendar=calendar,
        macro=MacroDay(date="2015-01-05", risk_condition=False),
        attack=AttackDay("2015-01-05", "ok", ranks, "2015-01-05"),
        defense=None,
        quotes=quotes,
        names={},
        overlay_vol20=0.40,
    )
    result = step_day(initial_state(), facts)
    save_day(conn, result, "allweather-v3")
    state = load_checkpoint(conn, "2015-01-06")
    assert state is not None
    assert state.overlay_exposure == 0.8
    row = conn.execute(
        "SELECT overlay_exposure_start, overlay_exposure, overlay_vol20 "
        "FROM allweather_state_daily WHERE date='2015-01-05'"
    ).fetchone()
    assert row["overlay_exposure_start"] == 1.0
    assert row["overlay_exposure"] == 0.8
    assert row["overlay_vol20"] == 0.40
    conn.close()
