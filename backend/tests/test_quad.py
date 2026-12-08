"""四标的策略核心口径测试: 无前视 / 事件因子重建 / 规则时序 / T+1。

这些断言对应实际踩过的坑, 改动引擎或抓取层必须先过本文件:
  - PB 分位只能用"上一完整自然月"(当月值次日生效 = 前视, 禁止);
  - 份额折算/分红必须还原成连续的全收益序列(510500 的 3.5 倍跳空曾把 TR 吹到 15%/年);
  - 信号 t 收盘产生、t+1 开盘成交, 买入当日不可卖;
  - 截断未来数据后, 历史买卖点必须逐笔不变(前缀性质 = 无前视的机器可验证形式)。
"""

from __future__ import annotations

import pytest

from quad.engine import (
    Indicators,
    build_indicators,
    confirm_extra_ok,
    cross_up,
    entry_weight,
    ma_series,
    pb_state_series,
    run_backtest,
    slope_series,
)
from quad.fetch import build_rows
from quad.report import curve_metrics, trade_stats


def mk_bars(closes: list[float], start_day: int = 1, factor: float = 1.0) -> list[dict]:
    """构造等比价序列(factor=1 表示已是全收益口径), 开=前收, 便于断言成交价。"""
    out = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i else c
        out.append(
            {
                "date": f"2020-01-{start_day + i:02d}",
                "open": o * factor,
                "high": max(o, c) * factor,
                "low": min(o, c) * factor,
                "close": c * factor,
                "raw_open": o,
                "raw_high": max(o, c),
                "raw_low": min(o, c),
                "raw_close": c,
                "factor": factor,
                "volume": 1.0,
            }
        )
    return out


def val_inst(ma: int = 3, buy: float = 0.2, sell: float = 0.5, confirm: int = 3) -> dict:
    return {"code": "TEST", "kind": "valuation", "ma": ma, "buy_pct": buy, "sell_pct": sell, "break_confirm": confirm}


def trend_inst(fast: int = 3, slow: int = 5, confirm: int = 10, gate: str = "price_above_slow") -> dict:
    return {
        "code": "TEST",
        "kind": "trend",
        "fast_ma": fast,
        "slow_ma": slow,
        "confirm_days": confirm,
        "gate": gate,
        "take_profit": 0.5,
    }


def test_ma_and_slope() -> None:
    vals = [1.0, 2.0, 3.0, 4.0, 5.0]
    ma = ma_series(vals, 3)
    assert ma[:2] == [None, None]
    assert ma[2] == pytest.approx(2.0) and ma[4] == pytest.approx(4.0)
    sl = slope_series(ma, 2)
    assert sl[3] is None  # ma[1] 为暖机 None → 长不到基准
    assert sl[4] == pytest.approx(2.0)


def test_pb_state_uses_previous_month_only() -> None:
    """当月 PB 不得参与当月信号(次月 1 日才生效), 且分位为扩展窗而非全样本。"""
    rows = [
        {"date": "2020-01-31", "pb": 1.0},
        {"date": "2020-02-29", "pb": 2.0},
        {"date": "2020-03-31", "pb": 0.5},  # 若用全样本, 2 月的分位会被 3 月的值拉低
    ]
    dates = ["2020-01-15", "2020-02-10", "2020-02-28", "2020-03-02", "2020-03-31", "2020-04-01"]
    st = pb_state_series(dates, rows)
    assert st[0] is None  # 1 月没有"完整上月", 不得用当月值
    assert st[1]["pb"] == 1.0 and st[2]["pb"] == 1.0  # 2 月用 1 月末
    assert st[3]["pb"] == 2.0 and st[3]["pct"] == pytest.approx(1.0)  # 扩窗: 2.0 是历史最高
    assert st[4]["pb"] == 2.0  # 3 月当月值(0.5)不得在 3 月生效
    assert st[5]["pb"] == 0.5 and st[5]["pct"] == pytest.approx(1 / 3)


def test_build_rows_dividend_and_split() -> None:
    """仿射后复权 hfq = a*raw + b: 分红= b 台阶, 折算= 原始价跳空; TR 必须连续。"""
    a = 0.4
    raw: dict[str, list[float]] = {}
    hfq: dict[str, list[float]] = {}
    idx: dict[str, float] = {}
    price, b = 10.0, 0.0
    days = [f"2020-06-{d:02d}" for d in range(1, 21)]
    for k, d in enumerate(days):
        if k == 10:  # 分红 0.5 元/份: 原始价下跌, b 台阶 +a*0.5
            price -= 0.5
            b += a * 0.5
        if k == 15:  # 份额折算 2:1: 原始价减半, 后复权价不变(仿射斜率 a 翻倍, 偏移 b 不变)
            price /= 2
            a = a * 2
        raw[d] = [price, price, price, price, 100.0]
        hfq[d] = [a * price + b, a * price + b, a * price + b, a * price + b, 100.0]
        idx[d] = 100.0
    rows, events = build_rows(raw, hfq, idx)
    assert [e["kind"] for e in events] == ["div", "split"]
    assert events[0]["date"] == days[10] and events[1]["date"] == days[15]
    # 分红日 TR 收益应为 +dps/前收; 折算日 TR 收益应为 0(无涨跌)
    tr = [r["close"] for r in rows]
    assert tr[10] / tr[9] == pytest.approx((10.0 - 0.5 + 0.5) / 10.0, rel=1e-9)
    assert tr[15] / tr[14] == pytest.approx(1.0, rel=1e-9)
    assert len(rows) == len(days)


def test_cross_up_definition() -> None:
    vals = [9.0, 10.0, 11.0]
    ma = [None, 10.5, 10.5]
    assert cross_up(vals, ma, 1) is False  # 前一日已在线上方
    assert cross_up(vals, ma, 2) is True


def test_valuation_rule_timing_t1() -> None:
    """上穿买入 → 次日开盘成交; 破线 3 日才卖; 买入当日不可卖。"""
    closes = [10.0, 9.0, 8.0, 9.5, 9.6, 9.4, 9.0, 8.6, 8.4, 8.2, 8.0, 7.8, 7.6, 7.4]
    bars = mk_bars(closes)
    inst = val_inst(ma=3, buy=0.2, sell=0.9, confirm=3)
    pb = [{"date": f"2019-{m:02d}-28", "pb": round(2.4 - 0.1 * m, 2)} for m in range(1, 13)]
    ind = build_indicators(bars, inst, pb)
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.trades, "PB 分位处于低位且上穿 MA3, 应买入"
    first = res.trades[0]
    i = next(k for k in range(1, len(bars)) if cross_up(ind.close, ind.ma_fast, k) and k >= ind.first_i)
    assert first.entry_i == i + 1  # t 收盘信号 → t+1 开盘成交
    assert first.entry_px == pytest.approx(closes[i])  # 开盘价 = 前收
    assert first.exit_i > first.entry_i + 1  # 破线 3 日才决策, 且 T+1
    assert "破MA" in first.reason


def test_trend_confirm_days_gate() -> None:
    """MA3 上穿后连续 10 日站稳才买: 入场应恰好在"上穿日 + 10"日开盘。"""
    closes = [10.0] * 30 + [9.0, 9.2, 9.6, 10.2] + [10.2 + 0.1 * k for k in range(1, 21)]
    bars = mk_bars(closes)
    inst = trend_inst(fast=3, slow=5, confirm=10)
    ind = build_indicators(bars, inst, [])
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.trades, "应产生一笔买入"
    cross_i = next(k for k in range(1, len(bars)) if cross_up(ind.close, ind.ma_fast, k) and k >= ind.first_i)
    assert res.trades[0].entry_i == cross_i + 10
    assert res.armed_count[cross_i] == 1


def test_trend_confirm_reset_blocks_buy() -> None:
    """确认期内只要收盘跌回 MA 下方, 计数清零, 不得买入。"""
    closes = [10.0] * 8 + [9.0, 9.2, 9.6, 10.2, 10.2, 10.2, 9.4] + [9.0 - 0.05 * k for k in range(1, 12)]
    bars = mk_bars(closes)
    inst = trend_inst(fast=3, slow=5, confirm=10, gate="price_above_slow")
    ind = build_indicators(bars, inst, [])
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert not res.trades or res.trades[0].entry_i > len(closes) - 1


def test_no_lookahead_prefix_property() -> None:
    """截断未来数据后, 历史成交点必须逐一相同(机器可验证的"无前视")。"""
    closes = [10 + (i % 7) * 0.3 - (i % 11) * 0.2 for i in range(60)]
    bars = mk_bars(closes)
    inst = trend_inst(fast=3, slow=5, confirm=3)
    ind_full = build_indicators(bars, inst, [])
    full = run_backtest(bars, inst, ind_full, cost=0.0)
    cut = 45
    ind_cut = build_indicators(bars[:cut], inst, [])
    part = run_backtest(bars[:cut], inst, ind_cut, cost=0.0)
    got = [(t.entry_date, t.exit_date, t.reason) for t in part.trades]
    want = [
        (t.entry_date, t.exit_date, t.reason)
        for t in full.trades
        if t.exit_date and t.exit_date <= bars[cut - 1]["date"]
    ]
    assert got == want


def test_metrics_flat_and_trade_stats() -> None:
    curve = [1.0] * 300
    m = curve_metrics(curve, [f"2020-{1 + k // 28:02d}-{1 + k % 28:02d}" for k in range(300)])
    assert m["cagr"] == 0 and m["mdd"] == 0
    assert trade_stats([], 1.0)["n_trades"] == 0


# ---------------------------------------------------------------- v2 新增规则
def test_valuation_confirm_10d_delays_entry() -> None:
    """510500 型: PB 低位 + 上穿 MA3 后需连续 3 日站稳才买, 入场 = 上穿日+3。"""
    closes = [10.0] * 12 + [9.0, 9.2, 9.6] + [9.6 + 0.05 * k for k in range(1, 12)]
    bars = mk_bars(closes)
    inst = val_inst(ma=3, buy=0.2, sell=0.9, confirm=3)
    inst["confirm_days"] = 3
    pb = [{"date": f"2019-{m:02d}-28", "pb": round(2.4 - 0.1 * m, 2)} for m in range(1, 13)]
    ind = build_indicators(bars, inst, pb)
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.trades, "PB 低位 + 站稳后应买入"
    cross_i = next(k for k in range(1, len(bars)) if cross_up(ind.close, ind.ma_fast, k) and k >= ind.first_i)
    assert res.trades[0].entry_i == cross_i + 3


def test_trailing_stop_arm_and_drawdown() -> None:
    """浮盈保护: 未达 10% 不激活; 激活后自最高收盘回撤 12% 才卖。

    用估值型标的隔离测试: PB 卖出线与破线次数都设高, 只留浮盈保护在起作用。
    """
    closes = [10.0] * 30 + [10.0, 10.2, 10.6, 11.0, 11.6, 11.5, 11.0, 10.6, 10.3, 10.0, 10.0]
    bars = mk_bars(closes)
    inst = val_inst(ma=3, buy=0.2, sell=0.99, confirm=999)
    inst.update({"trail_arm": 0.10, "trail_draw": 0.12})
    pb = [{"date": f"2019-{m:02d}-28", "pb": round(2.4 - 0.1 * m, 2)} for m in range(1, 13)]
    ind = build_indicators(bars, inst, pb)
    res = run_backtest(bars, inst, ind, cost=0.0)
    assert res.trades, "应买入"
    t = res.trades[0]
    assert t.trail_armed is True
    assert "浮盈保护" in t.reason


def test_atr_cap_blocks_chasing() -> None:
    """确认日收盘超过 MA+1.5×ATR 时不得追高(直接验 confirm_extra_ok)。"""
    inst = {
        "code": "T",
        "kind": "trend",
        "fast_ma": 3,
        "slow_ma": 5,
        "confirm_days": 1,
        "gate": "price_above_slow",
        "atr_window": 14,
        "atr_mult": 1.5,
    }
    ind = Indicators(close=[10.0, 12.5], ma_fast=[None, 10.0], ma_slow=[None, 10.0], atr=[None, 1.0])
    assert confirm_extra_ok(inst, ind, 1) is False  # 12.5 > 10 + 1.5×1 = 11.5
    ind.close = [10.0, 11.0]
    assert confirm_extra_ok(inst, ind, 1) is True  # 11.0 ≤ 11.5
    ind.atr = [None, None]
    assert confirm_extra_ok(inst, ind, 1) is False  # ATR 暖机期 → 不买


def test_vol_target_weight() -> None:
    """目标波动率仓位: w = min(1, 0.15/年化波动)。"""
    inst = {
        "code": "T",
        "kind": "trend",
        "fast_ma": 3,
        "slow_ma": 5,
        "confirm_days": 1,
        "gate": "price_above_slow",
        "weight_mode": "vol_target",
        "vol_target": 0.15,
    }
    ind = Indicators(close=[10.0], vol=[0.30])
    assert entry_weight(inst, ind, 0) == pytest.approx(0.5)
    ind.vol = [0.10]
    assert entry_weight(inst, ind, 0) == pytest.approx(1.0)  # 封顶满仓
    ind.vol = [None]
    assert entry_weight(inst, ind, 0) == 0.0  # 暖机期不下单


def test_slope_recheck_blocks_confirm() -> None:
    """确认日 MA200 斜率转负 → 重置, 不买(直接验 confirm_extra_ok)。"""
    inst = {
        "code": "T",
        "kind": "trend",
        "fast_ma": 20,
        "slow_ma": 200,
        "confirm_days": 10,
        "gate": "slope_up",
        "slope_recheck": True,
    }
    ind = Indicators(close=[10.0, 10.0], ma_slow=[None, 10.0], slope=[None, -0.1])
    assert confirm_extra_ok(inst, ind, 1) is False
    ind.slope = [None, 0.1]
    assert confirm_extra_ok(inst, ind, 1) is True
    ind.slope = [None, None]
    assert confirm_extra_ok(inst, ind, 1) is False


# ---------------------------------------------------------------- 实盘操作指引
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
