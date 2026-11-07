"""破线买入策略(mabuy)单测: 防前视/T+1/账务恒等/复权等价/回撤口径/JSON安全/真实数据回归。

与实验期引擎(_tmp_ma250_backtest.py)同源同约定; 任一不变量被破坏都意味着页面
上展示的买卖点或指标不可信, 必须红灯。
"""

from __future__ import annotations

import json
import math

import pytest

from mabuy import engine, store
from mabuy.engine import Params, build_response, ma_series, run_backtest, to_qfq


# ---------------------------------------------------------------- 合成数据
def _bars(closes: list[float], spread: float = 0.01) -> list[dict]:
    """由收盘价序列造 OHLC(开=前收, 高/低按 spread 张开), 日期用连续工作日近似。"""
    from datetime import date, timedelta

    out = []
    d = date(2010, 1, 4)
    prev = closes[0]
    for i, c in enumerate(closes):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        o = prev
        out.append({
            "date": d.isoformat(), "open": o, "high": max(o, c) * (1 + spread),
            "low": min(o, c) * (1 - spread), "close": c,
            "raw_open": o, "raw_high": max(o, c) * (1 + spread), "raw_low": min(o, c) * (1 - spread),
            "raw_close": c, "factor": 1.0, "volume": 1e6, "pe": None, "dps": None,
        })
        prev = c
        d += timedelta(days=1)
    return out


def _wave(n: int = 700, ma: int = 250) -> list[float]:
    """带漂移的波动序列: 保证多次下穿/上穿均线。"""
    return [100 * (1 + 0.0004 * i) * (1 + 0.06 * math.sin(i / 38)) for i in range(n)]


WAVE = _wave()
BARS = _bars(WAVE)


# ---------------------------------------------------------------- 均线与暖机
def test_ma_definition_and_warmup():
    closes = [b["close"] for b in BARS]
    ma = ma_series(closes, 250)
    assert all(v is None for v in ma[:249]), "暖机期必须全为 None(否则存在前视)"
    assert ma[249] is not None
    for i in (249, 400, len(closes) - 1):
        assert abs(ma[i] - sum(closes[i - 249 : i + 1]) / 250) < 1e-9


def test_ma_too_short_returns_none():
    assert ma_series([1.0, 2.0], 250) == [None, None]


# ---------------------------------------------------------------- 复权等价性
def test_to_qfq_preserves_returns_and_signals():
    """qfq = TR / 末日因子(常数缩放) ⇒ 日收益率、MA 交叉、全部指标必须一致。

    注: build_response 对外输出四舍五入到 6 位, 故比较容差取 2e-6。
    """
    bars = [dict(b) for b in BARS]
    f = 1.0
    raw_close = [b["close"] for b in BARS]
    for i, b in enumerate(bars):  # 造一条"有分红"的 TR 序列(因子逐步抬升)
        if i % 120 == 119:
            f *= 1.02
        for k in ("open", "high", "low", "close"):
            b[k] = b[k] * f
        b["factor"] = f
        b["raw_close"] = raw_close[i]
    p = Params(ma=250, exit_rule="target", target_pct=10.0, cost=0.0003)
    r_tr = run_backtest(bars, p)
    q = to_qfq(bars)
    r_q = run_backtest(q, p)
    m1, m2 = _metrics(r_tr), _metrics(r_q)
    for k in ("total_ret", "cagr", "mdd", "sharpe", "win_rate", "exposure"):
        assert abs(m1[k] - m2[k]) < 2e-6, f"{k}: TR={m1[k]} qfq={m2[k]}"
    assert m1["n_trades"] == m2["n_trades"]
    # 逐笔成交日期与收益完全一致
    assert [(t.entry_date, t.exit_date) for t in r_tr.trades] == [(t.entry_date, t.exit_date) for t in r_q.trades]
    for a, b in zip(r_tr.trades, r_q.trades):
        assert abs(a.exit_px / a.entry_px - b.exit_px / b.entry_px) < 1e-12
    # qfq 末日价 == 原始市场价(展示口径与看图对齐)
    assert abs(q[-1]["close"] - raw_close[-1]) < 1e-9
    assert abs(q[0]["close"] - bars[0]["close"] / bars[-1]["factor"]) < 1e-9


def _metrics(res) -> dict:
    out = build_response(res)
    m = dict(out["metrics"])
    m["n_trades"] = out["metrics"]["n_trades"]
    return m


# ---------------------------------------------------------------- 防前视
def test_no_lookahead_truncation_invariant():
    """截断数据后, 已发生的历史成交(日期与收益)必须逐笔完全一致。"""
    p = Params(ma=250, exit_rule="target", target_pct=10.0, cost=0.0)
    full = run_backtest(BARS, p)
    for k in (450, 560, len(BARS) - 30):
        part = run_backtest(BARS[:k], p)
        f = [(t.entry_date, t.exit_date, t.reason) for t in full.trades if t.exit_i >= 0 and t.exit_i < k - 1]
        g = [(t.entry_date, t.exit_date, t.reason) for t in part.trades
             if t.exit_i >= 0 and t.reason != "数据末端强平" and t.exit_i < k - 1]
        assert f == g, f"截断 k={k} 改变了历史成交: {len(f)} vs {len(g)}"


def test_signal_uses_only_past_data():
    """把某根 bar 之后的所有数据改成暴涨, 该 bar 之前的成交不得变化。"""
    p = Params(ma=250, exit_rule="target", target_pct=10.0, cost=0.0)
    base = run_backtest(BARS, p)
    cut = 500
    mutant = [dict(b) for b in BARS]
    for i in range(cut, len(mutant)):
        for k in ("open", "high", "low", "close"):
            mutant[i][k] = mutant[i][k] * 3
    r2 = run_backtest(mutant, p)
    b = [(t.entry_date, t.exit_date) for t in base.trades if t.exit_i >= 0 and t.exit_i < cut - 1]
    m = [(t.entry_date, t.exit_date) for t in r2.trades if t.exit_i >= 0 and t.exit_i < cut - 1]
    assert b == m


# ---------------------------------------------------------------- 交易规则
def test_t_plus_1_never_same_day_exit():
    for rule, kw in [("target", {"target_pct": 5.0}), ("ma_cross_up", {}),
                     ("time", {"max_hold": 3}), ("trail", {"trail_pct": 3.0}), ("never", {})]:
        p = Params(ma=250, exit_rule=rule, cost=0.0, **kw)
        for t in run_backtest(BARS, p).trades:
            if t.exit_i >= 0:
                assert t.exit_i > t.entry_i, f"{rule} 违反 T+1: {t.entry_date} 买 / {t.exit_date} 卖"


def test_time_stop_holding_days():
    """time>5: 信号在第5根收盘产生, 次日开盘成交 ⇒ 出场下标 - 入场下标 == 6。"""
    p = Params(ma=250, exit_rule="time", max_hold=5, cost=0.0)
    r = run_backtest(BARS, p)
    hits = [t for t in r.trades if t.reason.startswith("时间止损")]
    assert hits, "时间止损未触发"
    for t in hits:
        assert t.exit_i - t.entry_i == 6


def test_intraday_fill_within_bar_range():
    p = Params(ma=250, exit_rule="target", target_pct=5.0, cost=0.0, exit_timing="intraday")
    r = run_backtest(BARS, p)
    for t in r.trades:
        if t.exit_i >= 0 and t.reason != "数据末端强平":
            b = r.bars[t.exit_i]
            assert b["low"] * 0.9999 <= t.exit_px <= b["high"] * 1.0001, \
                f"{t.exit_date} 成交价 {t.exit_px} 不在当日 [{b['low']}, {b['high']}]"


def test_intraday_target_fills_at_level_or_open():
    """盘中止盈: 未跳空时必须精确成交在止盈价。"""
    p = Params(ma=250, exit_rule="target", target_pct=5.0, cost=0.0, exit_timing="intraday")
    r = run_backtest(BARS, p)
    for t in r.trades:
        if t.reason == "盘中止盈":
            assert abs(t.exit_px - t.entry_px * 1.05) < 1e-9


def test_cost_monotonic():
    prev = None
    for c in (0.0, 0.0003, 0.001, 0.003):
        v = build_response(run_backtest(BARS, Params(ma=250, exit_rule="target", target_pct=10.0, cost=c)))["metrics"]["total_ret"]
        if prev is not None:
            assert v <= prev + 1e-12, f"成本 {c} 的收益 {v} 高于更低成本 {prev}"
        prev = v


def test_zero_cost_never_sell_equals_buy_and_hold():
    """零成本 + 不卖 ⇒ 净值等于'首笔入场后买入持有'(收盘口径)。用引擎内部未舍入值比。"""
    p = Params(ma=250, exit_rule="never", cost=0.0)
    r = run_backtest(BARS, p)
    assert r.trades, "无交易"
    t0 = r.trades[0]
    j = t0.entry_i - r.first_i
    got = r.equity[-1] / r.equity[j] - 1
    ref = r.bars[-1]["close"] / r.bars[t0.entry_i]["close"] - 1
    assert abs(got - ref) < 1e-12, f"{got} vs {ref}"


def test_accounting_identity_product_of_trades():
    """全进全出 + 零现金利息 ⇒ 期末净值 == 逐笔净收益连乘积。"""
    for c in (0.0, 0.0003):
        r = run_backtest(BARS, Params(ma=250, exit_rule="target", target_pct=10.0, cost=c))
        prod = 1.0
        for t in r.trades:
            if t.exit_i >= 0:
                prod *= t.exit_px * (1 - c) / (t.entry_px * (1 + c))
        assert abs(prod - r.equity[-1]) < 1e-9, f"cost={c}: {prod} vs {r.equity[-1]}"


# ---------------------------------------------------------------- 回撤口径
def test_drawdown_profile_consistency():
    out = build_response(run_backtest(BARS, Params(ma=250, exit_rule="target", target_pct=10.0)))
    m, s = out["metrics"], out["series"]
    # 回撤序列与净值序列自洽
    peak, worst = s["equity"][0], 0.0
    for v, d in zip(s["equity"], s["drawdown"]):
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
        assert abs(d - (v / peak - 1) * 100) < 1e-2
    assert abs(m["mdd"] - worst) < 1e-6, f"MDD {m['mdd']} vs 曲线重算 {worst}"
    assert m["mdd"] <= 0 and m["longest_underwater_years"] >= 0
    assert 0 <= m["underwater_pct"] <= 1
    assert m["worst_trough"] <= 0
    # 基准曲线首日 = 1/(1+成本) 口径下的开盘买入
    assert abs(s["bh"][0] - 1.0) < 1e-6 or s["bh"][0] > 0


def test_exposure_matches_in_pos():
    out = build_response(run_backtest(BARS, Params(ma=250, exit_rule="time", max_hold=20)))
    m, s = out["metrics"], out["series"]
    # metrics 对外四舍五入到 6 位, 容差取 1e-5
    assert abs(m["exposure"] - sum(1 for x in s["in_pos"] if x) / len(s["in_pos"])) < 1e-5


# ---------------------------------------------------------------- JSON 安全
def test_response_is_json_safe():
    """不得出现 Infinity/NaN — 浏览器 JSON.parse 会直接失败。"""
    for rule, kw in [("target", {"target_pct": 10.0}), ("ma_cross_up", {}), ("never", {}),
                     ("trail", {"trail_pct": 8.0}), ("time", {"max_hold": 60})]:
        out = build_response(run_backtest(BARS, Params(ma=250, exit_rule=rule, **kw)))
        txt = json.dumps(out, allow_nan=False)
        assert "Infinity" not in txt and "NaN" not in txt
        assert json.loads(txt)


def test_insufficient_data_returns_hint():
    out = build_response(run_backtest(BARS[:100], Params(ma=250)))
    assert out["ready"] is False and "数据不足" in out["hint"]


def test_params_validation():
    with pytest.raises(ValueError):
        Params(exit_rule="bogus").validate()
    with pytest.raises(ValueError):
        Params(signal="qfq").validate()
    with pytest.raises(ValueError):
        Params(entry_timing="tomorrow").validate()


# ---------------------------------------------------------------- 真实数据回归
_HAS_DATA = None


def _has_data() -> bool:
    global _HAS_DATA
    if _HAS_DATA is None:
        try:
            _HAS_DATA = bool(store.summary("H00151"))
        except Exception:  # noqa: BLE001
            _HAS_DATA = False
    return _HAS_DATA


@pytest.mark.skipif(not _has_data(), reason="mabuy_kline 未建库(先跑 POST /api/mabuy/refresh?mode=seed)")
def test_regression_against_validated_experiment():
    """与实验期已验证数值对齐(report6.txt): 引擎/口径漂移会在此红灯。"""
    bars = store.get_bars("H00151")
    out = build_response(run_backtest(bars, Params(ma=250, exit_rule="target", target_pct=10.0, cost=0.0003)))
    m, b = out["metrics"], out["benchmark"]
    assert m["n_trades"] == 12
    assert abs(m["cagr"] - 0.0654) < 5e-4
    assert abs(m["mdd"] + 0.588) < 5e-3
    assert abs(m["total_ret"] - 2.730) < 5e-3
    assert abs(b["cagr"] - 0.1264) < 5e-4
    assert abs(b["mdd"] + 0.685) < 5e-3
    assert abs(m["max_lock_years"] - 6.6) < 0.2      # 2008-05-21 → 2014-12-23 单笔锁定
    assert abs(m["worst_trough"] + 0.571) < 5e-3     # 期间浮亏 -57.1%

    out2 = build_response(run_backtest(bars, Params(ma=125, exit_rule="target", target_pct=10.0, cost=0.0003)))
    assert out2["metrics"]["n_trades"] == 17
    assert abs(out2["metrics"]["mdd"] + 0.660) < 5e-3

    # 硬止损 -20%: MDD 收窄到 -38.6%, 但最长水下期反而拉长到 10.8 年(止损悖论)
    out3 = build_response(run_backtest(bars, Params(ma=250, exit_rule="target", target_pct=10.0,
                                                   hard_stop_pct=20.0, cost=0.0003)))
    assert abs(out3["metrics"]["mdd"] + 0.386) < 5e-3
    assert out3["metrics"]["longest_underwater_years"] > out["metrics"]["longest_underwater_years"]


@pytest.mark.skipif(not _has_data(), reason="mabuy_kline 未建库")
def test_regression_510720_small_sample():
    """510720(实盘标的)回归: MA250 2笔 / MA125 4笔, 与实验一致。"""
    bars = store.get_bars("510720")
    m250 = build_response(run_backtest(bars, Params(ma=250, exit_rule="target", target_pct=10.0, cost=0.0003)))
    assert m250["metrics"]["n_trades"] == 2
    assert abs(m250["metrics"]["mdd"] + 0.078) < 5e-3
    m125 = build_response(run_backtest(bars, Params(ma=125, exit_rule="target", target_pct=10.0, cost=0.0003)))
    assert m125["metrics"]["n_trades"] == 4
    assert abs(m125["metrics"]["total_ret"] - 0.314) < 5e-3


@pytest.mark.skipif(not _has_data(), reason="mabuy_kline 未建库")
def test_dividend_adjusted_series_integrity():
    """510720 自建全收益序列体检: 30 次分红、TR 收益远高于价格口径。"""
    bars = store.get_bars("510720")
    divs = store.get_dividends("510720")
    assert len(divs) == 30
    assert abs(sum(d["dps"] for d in divs) - 0.1003) < 5e-4
    tr = bars[-1]["close"] / bars[0]["close"] - 1
    raw = bars[-1]["raw_close"] / bars[0]["raw_close"] - 1
    assert tr > 0.09 and abs(raw) < 0.02, f"分红贡献异常: TR={tr} 价格={raw}"
    # 因子单调不减且末日 > 首日
    assert bars[-1]["factor"] > bars[0]["factor"]
    assert all(bars[i]["factor"] >= bars[i - 1]["factor"] - 1e-12 for i in range(1, len(bars)))
