"""盘中跳变行为验证：同一天内 up10 跨越本侧线，preview 判定立即翻转（引擎无防抖）。

背景：2026-09 结算数据一个月内攻防来回切换 5 次；盘中快照每 60 秒用最新行情重算
preview，`up_ratio_ma10`（10 日均值）随盘中涨跌家数变化而移动。本测试固化三点：
1. 进攻侧 35% 线：同日同持仓，up10 差 2pp → 动作完全不同（跳变存在，无防抖）；
2. 防御侧 30% 滞回带：30~35% 灰区两侧不同判，且出防还要过偶数日闸；
3. 跳变只发生在 preview 展示层，官方账本只在收盘结算后写一次。
"""

from __future__ import annotations

from pentad.finance.allweather.engine.models import (
    ATTACK,
    BEAR,
    BULL,
    DEFENSE,
    AttackDay,
    AttackRank,
    DayFacts,
    EngineState,
    Holding,
    MacroDay,
    Quote,
)
from pentad.finance.allweather.engine.regime import hysteresis_regime
from pentad.finance.allweather.engine.step import step_day

# 2026-09-15 是偶数允许日且非轮动节点，2026-09-16 两者皆非（相对锚点序号 1 为奇数）
CALENDAR = ("2026-09-15", "2026-09-16")
DAY = "2026-09-16"


def _macro(day: str, up10: float | None, *, risk: bool = True) -> MacroDay:
    return MacroDay(
        date=day,
        risk_condition=risk,
        breadth60=0.05,
        breadth_threshold=0.30,
        up_ratio_ma10=up10,
        hs300_close=3800.0,
        hs300_ma250=4000.0,
        hs300_below_ma250=risk,
    )


def _facts(day: str, up10: float | None) -> DayFacts:
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    codes = [row.code for row in ranks] + ["511010"]
    return DayFacts(
        date=day,
        calendar=CALENDAR,
        macro=_macro(day, up10),
        attack=AttackDay(day, "ok", ranks, day),
        defense=None,
        quotes={code: Quote(code, 1.0, day, False) for code in codes},
        names={},
    )


def _state(state: str, codes: tuple[str, ...]) -> EngineState:
    holdings = tuple(
        Holding(
            code=code,
            name=code,
            weight=1.0 / len(codes),
            close=1.0,
            price_date="2026-09-15",
            entry_date="2026-09-15",
        )
        for code in codes
    )
    return EngineState(
        date="2026-09-15",
        state=state,
        holdings=holdings,
        cash_weight=0.0,
        nav=1.0,
        last_rebalance_date="2026-09-15",
        segment_start_date="2026-09-15",
        segment_start_nav=1.0,
        overlay_exposure=1.0,
    )


def test_regime_side_line_crossing_flips_within_same_day() -> None:
    """纯判定层：进攻侧 35% 线上下 2pp，同日两判（这就是盘中跳变的根源）。"""
    assert hysteresis_regime(_macro(DAY, 0.36), ATTACK) == BEAR
    assert hysteresis_regime(_macro(DAY, 0.34), ATTACK) == BULL
    # 防御侧滞回带：32% 仍判熊（不许出防），29% 才判牛（开门）
    assert hysteresis_regime(_macro(DAY, 0.32), DEFENSE) == BEAR
    assert hysteresis_regime(_macro(DAY, 0.29), DEFENSE) == BULL


def test_attack_preview_flips_on_intraday_up10_no_debounce() -> None:
    """step_day 层：同一天同一持仓，仅 up10 差 2pp → 动作从切防翻到持有，无防抖。"""
    attack = _state(ATTACK, tuple(f"C{i}" for i in range(1, 6)))

    bear_run = step_day(attack, _facts(DAY, 0.36))
    assert bear_run.state == DEFENSE
    assert bear_run.reason == "defense_enter"
    assert bear_run.is_rebalance is True

    bull_run = step_day(attack, _facts(DAY, 0.34))
    assert bull_run.state == ATTACK
    assert bull_run.reason == "attack_hold"
    assert bull_run.is_rebalance is False


def test_defense_exit_needs_both_band_and_even_day() -> None:
    """防御出防要同时过两闸：滞回线（≤30%）+ 偶数日；盘中只满足其一也不会跳成切攻。"""
    defense = _state(DEFENSE, ("511010",))

    # 09-16 奇数日：即使出清（29%）也只提示不动
    odd_exit = step_day(defense, _facts(DAY, 0.29))
    assert odd_exit.state == DEFENSE
    assert odd_exit.reason == "defense_hold_bull"

    # 09-15 偶数日 + 出清：才真正切攻
    even_facts = _facts("2026-09-15", 0.29)
    even_exit = step_day(
        EngineState(
            date="2026-09-14",
            state=DEFENSE,
            holdings=defense.holdings,
            cash_weight=0.0,
            nav=1.0,
            last_rebalance_date="2026-09-14",
            segment_start_date="2026-09-14",
            segment_start_nav=1.0,
            overlay_exposure=1.0,
        ),
        even_facts,
    )
    assert even_exit.state == ATTACK
    assert even_exit.reason == "defense_exit"


def test_flips_counted_from_today_snapshot_series() -> None:
    """展示层跳变统计：从当日 preview 快照序列数出翻转次数（只读，不重算）。"""
    import sqlite3

    from pentad.application.queries.today.allweather import _decision_flips
    from pentad.composition import build_readers, ensure_schemas
    from pentad.finance.today_api import PREVIEW_KIND, get_today_writer

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    readers = build_readers()
    day = "2026-09-16"
    series = [
        ("2026-09-16 10:00:00", "attack", "bull"),
        ("2026-09-16 10:01:00", "defense", "bear"),  # 跳变 1
        ("2026-09-16 10:02:00", "defense", "bear"),  # 不变
        ("2026-09-16 10:03:00", "attack", "bull"),  # 跳变 2
    ]
    writer = get_today_writer()
    for ts, state, regime in series:
        writer.save_snapshot(conn, PREVIEW_KIND, day, ts, {"state": state, "regime": regime})
    flips = _decision_flips(readers, conn, day)
    assert flips is not None
    assert flips["samples"] == 4
    assert flips["state_flips"] == 2
    assert flips["regime_flips"] == 2
    assert flips["last_flip_at"] == "2026-09-16 10:03:00"
    # 无快照/单快照日返回 None，不抛错
    assert _decision_flips(readers, conn, "2026-09-17") is None
    conn.close()
