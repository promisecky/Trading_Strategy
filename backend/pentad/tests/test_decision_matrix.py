"""决策分支全矩阵预演：穷举 step_day 的 11 个 reason 码与滞回/日历/拆分边界。

与 docs/allweather-rules.md 的决策流水线一一对应，作为盘中无法实时验证时的
提前演练：合成日历控制网格奇偶（idx%6==4 轮动、idx%2==0 偶数准入），
合成宏观控制 危险象限×up10 三带（>35 / 30~35 灰区 / ≤30），
拆分插队用 split_trigger + split_penalized_codes 直接注入。
任何引擎分支改动都必须让本矩阵保持全绿。
"""

from __future__ import annotations

from datetime import date, timedelta

from pentad.finance.allweather.engine.models import (
    ATTACK,
    CASH,
    DEFENSE,
    AttackDay,
    AttackRank,
    DayFacts,
    DefenseCandidate,
    DefenseDay,
    EngineState,
    Holding,
    MacroDay,
    Quote,
)
from pentad.finance.allweather.engine.regime import raw_danger_regime
from pentad.finance.allweather.engine.step import step_day
from pentad.finance.rankings.constants import TREASURY_CODE

# 目标日在合成日历中的下标：10→轮动日(10%6==4)，12→偶数非节点，11→奇数日
IDX_REBALANCE = 10
IDX_EVEN = 12
IDX_ODD = 11


def _calendar(idx: int) -> tuple[str, ...]:
    return tuple((date(2015, 1, 5) + timedelta(days=i)).isoformat() for i in range(idx + 1))


def _macro(day: str, up10: float | None, *, risk: bool) -> MacroDay:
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


def _attack_state(idx: int) -> EngineState:
    prev = _calendar(idx)[-2]
    codes = tuple(f"C{i}" for i in range(1, 6))
    return EngineState(
        date=prev,
        state=ATTACK,
        holdings=tuple(
            Holding(code=c, name=c, weight=0.2, close=1.0, price_date=prev, entry_date=prev)
            for c in codes
        ),
        cash_weight=0.0,
        nav=1.0,
        last_rebalance_date=prev,
        segment_start_date=prev,
        segment_start_nav=1.0,
        overlay_exposure=1.0,
    )


def _state(state: str, idx: int) -> EngineState:
    base = _attack_state(idx)
    if state == CASH:
        return EngineState(
            date=base.date, state=CASH, holdings=(), cash_weight=1.0, nav=1.0,
            last_rebalance_date=None, segment_start_date=base.date, segment_start_nav=1.0,
            overlay_exposure=1.0,
        )
    if state == DEFENSE:
        codes = ("D1", "D2", "D3", TREASURY_CODE)
        weights = (0.13333333, 0.13333333, 0.13333334, 0.6)
        return EngineState(
            date=base.date, state=DEFENSE,
            holdings=tuple(
                Holding(code=c, name=c, weight=w, close=1.0, price_date=base.date, entry_date=base.date)
                for c, w in zip(codes, weights)
            ),
            cash_weight=0.0, nav=1.0, last_rebalance_date=base.date,
            segment_start_date=base.date, segment_start_nav=1.0, overlay_exposure=1.0,
        )
    return base


def _facts(
    idx: int,
    *,
    risk: bool,
    up10: float | None,
    split_trigger: bool = False,
    penalized: tuple[str, ...] = (),
) -> DayFacts:
    cal = _calendar(idx)
    day = cal[idx]
    ranks = tuple(AttackRank(f"C{i}", i, 0.5 - i * 0.01) for i in range(1, 9))
    candidates = tuple(
        DefenseCandidate(code=f"D{i}", rank=i, name=f"D{i}", score=0.9 - i * 0.1, selected=i <= 3, vol=0.1)
        for i in range(1, 6)
    )
    codes = [row.code for row in ranks] + [f"D{i}" for i in range(1, 6)] + [TREASURY_CODE]
    codes += [f"C{i}" for i in range(1, 6)] + ["D1", "D2", "D3"]
    return DayFacts(
        date=day,
        calendar=cal,
        macro=_macro(day, up10, risk=risk),
        attack=AttackDay(day, "ok", ranks, day),
        defense=DefenseDay(day, "ok", candidates, day),
        quotes={code: Quote(code, 1.0, day, False) for code in set(codes)},
        names={},
        split_trigger=split_trigger,
        split_penalized_codes=frozenset(penalized),
    )


def _run(state: str, idx: int, **kw):
    return step_day(_state(state, idx), _facts(idx, **kw))


# ---------- 进攻泳道 ----------

def test_attack_bear_enter_immediate_on_odd_day() -> None:
    """#1 判熊（危险+up10>35）→ 当天切防，奇数日也执行。"""
    r = _run(ATTACK, IDX_ODD, risk=True, up10=0.36)
    assert r.state == DEFENSE
    assert r.reason == "defense_enter"
    assert {p.code for p in r.positions} - {TREASURY_CODE} == {"D1", "D2", "D3"}


def test_attack_panic_exhaustion_still_rotates_on_node() -> None:
    """#2 危险但 up10≤35（恐慌出清=非熊）→ 轮动日照常换票。"""
    r = _run(ATTACK, IDX_REBALANCE, risk=True, up10=0.34)
    assert r.state == ATTACK
    assert r.reason == "attack_rotate"
    assert r.is_rebalance is True


def test_attack_bull_rotates_on_node() -> None:
    """#3 安全区 + 轮动日 → attack_rotate。"""
    r = _run(ATTACK, IDX_REBALANCE, risk=False, up10=0.5)
    assert r.reason == "attack_rotate"


def test_attack_split_clean_excludes_penalized_and_refills() -> None:
    """#4 非节点 + 拆分 T+1 命中持仓 → 插队强换，被罚票剔除并按排名补足。"""
    r = _run(ATTACK, IDX_ODD, risk=False, up10=0.5, split_trigger=True, penalized=("C2", "C3"))
    assert r.reason == "split_clean"
    held = {p.code for p in r.positions}
    assert "C2" not in held and "C3" not in held
    assert len(held) == 5  # TOP5 满编补足


def test_attack_hold_off_node() -> None:
    """#5 非熊非节点无拆分 → 装死。"""
    r = _run(ATTACK, IDX_ODD, risk=False, up10=0.5)
    assert r.reason == "attack_hold"
    assert r.is_rebalance is False


def test_attack_missing_up10_treated_as_bear() -> None:
    """#15 up10 缺失 + 危险象限 → 按判熊处理。"""
    r = _run(ATTACK, IDX_ODD, risk=True, up10=None)
    assert r.reason == "defense_enter"


# ---------- 防御泳道 ----------

def test_defense_bear_rebalance_on_node() -> None:
    """#6 判熊 + 轮动日 → 防御再平衡。"""
    r = _run(DEFENSE, IDX_REBALANCE, risk=True, up10=0.32)
    assert r.state == DEFENSE
    assert r.reason == "defense_rebalance"


def test_defense_bear_hold_off_node() -> None:
    """#7 判熊 + 非节点 → 装死。"""
    r = _run(DEFENSE, IDX_ODD, risk=True, up10=0.32)
    assert r.reason == "defense_hold"


def test_defense_exit_needs_even_day() -> None:
    """#8 象限解除 + 偶数日 → 切进攻。"""
    r = _run(DEFENSE, IDX_EVEN, risk=False, up10=0.5)
    assert r.state == ATTACK
    assert r.reason == "defense_exit"


def test_defense_panic_exhaustion_opens_exit_gate() -> None:
    """#9 危险但 up10≤30（出清=非熊）+ 偶数日 → 出防门开。"""
    r = _run(DEFENSE, IDX_EVEN, risk=True, up10=0.28)
    assert r.reason == "defense_exit"


def test_defense_bull_odd_day_hint() -> None:
    """#10 非熊 + 奇数日 → 装死并提示宏观转牛。"""
    r = _run(DEFENSE, IDX_ODD, risk=False, up10=0.5)
    assert r.state == DEFENSE
    assert r.reason == "defense_hold_bull"


def test_hysteresis_band_sides_differ() -> None:
    """#16 滞回双侧：防御侧 31% 仍判熊（不许出防），29% 判牛开门。"""
    hold = _run(DEFENSE, IDX_EVEN, risk=True, up10=0.31)
    exit_ = _run(DEFENSE, IDX_EVEN, risk=True, up10=0.29)
    # 31%>30 → 熊；idx12 是偶数日但非轮动节点（12%6==0），所以是 defense_hold 而非再平衡
    assert hold.reason == "defense_hold"
    assert exit_.reason == "defense_exit"


# ---------- 现金泳道 ----------

def test_cash_even_day_initial_buy_defense_when_bear() -> None:
    """#11 现金 + 判熊 + 偶数日 → 建仓防御。"""
    r = _run(CASH, IDX_EVEN, risk=True, up10=0.36)
    assert r.state == DEFENSE
    assert r.reason == "initial_buy"


def test_cash_odd_day_hold() -> None:
    """#12 现金 + 奇数日 → 持币等待。"""
    r = _run(CASH, IDX_ODD, risk=False, up10=0.5)
    assert r.state == CASH
    assert r.reason == "initial_hold"


# ---------- 牛攻熊空（raw_danger + bear_target=CASH） ----------

def _run_cash_policy(state: str, idx: int, **kw):
    facts_kw = {k: v for k, v in kw.items()}
    return step_day(
        _state(state, idx),
        _facts(idx, **facts_kw),
        bear_target=CASH,
        regime_policy=raw_danger_regime,
    )


def test_attack_cash_bear_stays_cash_even_on_entry_day() -> None:
    """#13 牛攻熊空：危险象限（无出清豁免）→ 偶数日也不建仓。"""
    r = _run_cash_policy(CASH, IDX_EVEN, risk=True, up10=0.28)
    assert r.state == CASH
    assert r.reason == "bear_cash_hold"


def test_attack_cash_bull_entry_buys_attack() -> None:
    """#14 牛攻熊空：非危险 + 偶数日 → 建仓进攻。"""
    r = _run_cash_policy(CASH, IDX_EVEN, risk=False, up10=0.5)
    assert r.state == ATTACK
    assert r.reason == "initial_buy"


def test_attack_cash_no_panic_exemption_switches_to_cash() -> None:
    """牛攻熊空：危险象限当日清仓，up10≤30 也不豁免（与全天候出清口径相反）。"""
    r = _run_cash_policy(ATTACK, IDX_ODD, risk=True, up10=0.20)
    assert r.state == CASH
    # 牛攻熊空转现金有专用 reason 码 cash_enter（区别于全天候的 defense_enter）
    assert r.reason == "cash_enter"


# ---------- 稳定性 ----------

def test_weights_stable_to_eight_decimals() -> None:
    """同输入两次运行，持仓权重逐位一致（8 位小数确定性）。"""
    a = _run(ATTACK, IDX_REBALANCE, risk=False, up10=0.5)
    b = _run(ATTACK, IDX_REBALANCE, risk=False, up10=0.5)
    assert [(p.code, p.weight) for p in a.positions] == [(p.code, p.weight) for p in b.positions]
