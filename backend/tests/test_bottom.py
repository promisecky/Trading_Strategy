"""寻底策略引擎单测: 底部区检测/防前视/组合回测手算对照。"""

from __future__ import annotations

from bottom.engine import (
    above_run_series,
    below_series,
    build_norm,
    detect_episodes,
    run_portfolio,
    step_tranches,
)


def _below(pattern: str) -> list[bool]:
    return [c == "T" for c in pattern]


def test_detect_episodes_confirm_and_short_dip():
    # 5 天跌破(≥confirm=3)成区; 2 天假跌破不成区
    below = _below("F" * 10 + "T" * 5 + "F" * 30 + "T" * 2 + "F" * 30)
    eps = detect_episodes(below, confirm=3, gap=20)
    assert len(eps) == 1
    st, en, tr = eps[0]
    assert (st, en) == (10, 14)
    assert tr == [12]  # 确认窗口末日 = 区首+confirm-1


def test_detect_episodes_gap_merge_and_recross_tranche():
    # 区内 10 天反弹(≤gap=20)合并; 重新跌破产生加仓点
    below = _below("T" * 5 + "F" * 10 + "T" * 5 + "F" * 25)
    eps = detect_episodes(below, confirm=3, gap=20)
    assert len(eps) == 1
    st, en, tr = eps[0]
    assert (st, en) == (0, 19)
    assert tr == [2, 15]


def test_detect_episodes_gap_split():
    # 反弹 >gap 天 → 两个独立区
    below = _below("T" * 5 + "F" * 21 + "T" * 5 + "F" * 25)
    eps = detect_episodes(below, confirm=3, gap=20)
    assert len(eps) == 2
    assert eps[0][0] == 0 and eps[1][0] == 26


def test_no_lookahead_signal_uses_only_past():
    """防前视: 截断到区首确认日, 区首与首个加仓点不变(信号不依赖未来数据)。"""
    below = _below("F" * 5 + "T" * 6 + "F" * 10 + "T" * 4 + "F" * 30)
    eps = detect_episodes(below, confirm=3, gap=20)
    st, en, tr = eps[0]
    cut = tr[0] + 1
    eps2 = detect_episodes(below[:cut], confirm=3, gap=20)
    assert eps2[0][0] == st
    assert eps2[0][2][0] == tr[0]


def test_above_run_series():
    assert above_run_series(_below("TTFFTT")) == [0, 0, 1, 2, 0, 0]


def test_build_norm_base():
    dates = ["2006-12-29", "2007-01-04", "2007-01-05"]
    eq = [100.0, 110.0, 90.0]
    bond = [50.0, 55.0, 60.0]
    ds, e, b = build_norm(dates, eq, bond, "2006-12-29")
    assert ds == dates
    assert e[0] == 1.0 and b[0] == 1.0
    assert abs(e[1] - 1.1) < 1e-9 and abs(b[2] - 1.2) < 1e-9


def test_step_tranches_adds_on_drops_not_recross():
    """v2 加仓: 区首 + 区内每跌5%; 磨底阴跌(不反弹)也加仓, 反弹再跌破不重复加。"""
    # 区: 0..9 below; eq: 1.00 → 0.97(不触5%) → 0.94(触) → 反弹 → 0.93(再触, 因较上次0.94跌>5%? 0.93/0.94-1=-1.1% 不触)
    below = [True] * 10 + [False] * 30
    eq = [1.00, 0.99, 0.97, 0.96, 0.94, 0.95, 0.96, 0.93, 0.92, 0.91] + [1.2] * 30
    eps = detect_episodes(below, confirm=3, gap=20)
    tr = step_tranches(eps, eq, below, step_pct=5.0)
    # 区首0; 0.94<=1.00*0.95 → idx4; 其后 0.91>0.94*0.95=0.893 不触
    assert tr == [0, 4]


def test_run_portfolio_target30_hand_calc():
    dates = [f"d{i}" for i in range(5)]
    eq = [1.0, 1.0, 1.3, 1.4, 1.4]
    bond = [2.0] * 5  # 恒 below → 不影响 TARGET30 卖出
    below = below_series(eq, bond)
    m, trades, curve = run_portfolio(dates, eq, bond, below, [1], "TARGET30", lag=0,
                                     alloc=1.0, above_run=above_run_series(below))
    assert len(trades) == 1
    assert trades[0]["entry_date"] == "d1" and trades[0]["sell_date"] == "d2"
    assert abs(trades[0]["ret_pct"] - 30.0) < 1e-6
    # 期末现金另吃 2 天闲置利息, 总收益略高于 30%
    assert 30.0 <= m["total_pct"] <= 30.05
    assert m["rounds"] == 1 and m["win_pct"] == 100.0


def test_run_portfolio_idle_bond_accrual():
    """空仓底仓吃债线日收益: 无信号时权益=债线累计涨幅。"""
    dates = [f"d{i}" for i in range(4)]
    eq = [10.0] * 4
    bond = [1.0, 1.01, 1.0201, 1.030301]
    below = [False] * 4
    m, trades, curve = run_portfolio(dates, eq, bond, below, [], "EXIT_EPISODE", lag=0,
                                     above_run=above_run_series(below), idle="bond")
    assert abs(curve[-1][1] - 1.030301) < 1e-9
    assert trades == []


def test_run_portfolio_alloc_cap_no_cash():
    """alloc 上限可用现金: 同日第二个信号无现金则跳过。"""
    dates = [f"d{i}" for i in range(4)]
    eq = [1.0, 1.0, 1.1, 1.1]
    bond = [2.0] * 4
    below = below_series(eq, bond)
    m, trades, _ = run_portfolio(dates, eq, bond, below, [0, 1], "HOLD250", lag=0,
                                 alloc=1.0, above_run=above_run_series(below))
    assert m["rounds"] == 0  # 未到期不平仓
    assert m["open"] == 1  # 第二个信号因无现金跳过
