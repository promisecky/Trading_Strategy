from __future__ import annotations

import pytest

from quad.engine import (
    build_indicators,
    run_backtest,
)
from tests.test_quad import mk_bars, val_inst


def _val_pb_rows() -> list[dict]:
    return [{"date": f"2019-{m:02d}-28", "pb": round(2.4 - 0.1 * m, 2)} for m in range(1, 13)]


def test_pending_buy_reported_for_next_open() -> None:
    """末日收盘成立买入信号 → Result.pending_action='buy', 指引为下一交易日开盘买入。"""
    from quad.report import current_state

    bars = mk_bars([10.0] * 30 + [9.8, 10.6])
    inst = val_inst(ma=3, buy=0.2, sell=0.9, confirm=3)
    ind = build_indicators(bars, inst, _val_pb_rows())
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.pending_action == "buy"
    assert res.pending_weight == pytest.approx(1.0)
    g = current_state(bars, inst, ind, res, next_td="2020-02-03")["guidance"]
    assert g["action"] == "BUY"
    assert "2020-02-03" in g["title"] and "买入" in g["title"]
    assert any("建议仓位" in line for line in g["lines"])


def test_pending_sell_reported_when_last_bar_breaks() -> None:
    """持仓中末日收盘跌破 MA3 → pending_action='sell', 指引为下一交易日开盘清仓。"""
    from quad.report import current_state

    bars = mk_bars([10.0] * 30 + [10.4, 10.5, 10.6, 10.7, 9.0])
    inst = val_inst(ma=3, buy=0.2, sell=0.99, confirm=1)
    ind = build_indicators(bars, inst, _val_pb_rows())
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.pending_action == "sell"
    state = current_state(bars, inst, ind, res, next_td="2020-02-03")
    assert state["guidance"]["action"] == "SELL"
    assert "清仓" in state["guidance"]["title"]


def test_guidance_wait_excludes_break_days() -> None:
    """空仓无信号 → WAIT; "距买入还差"不得混入持仓期的"破线天数"卖出条件。"""
    from quad.report import current_state

    bars = mk_bars([10.0] * 32)
    inst = val_inst(ma=3, buy=0.2, sell=0.5, confirm=3)
    ind = build_indicators(bars, inst, _val_pb_rows())
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.pending_action is None
    g = current_state(bars, inst, ind, res, next_td="2020-02-03")["guidance"]
    assert g["action"] == "WAIT"
    assert "破 MA" not in g["lines"][0]
    assert all(c["key"] in {"pb", "cross", "confirm", "gate", "atr"} for c in g["watch"])
