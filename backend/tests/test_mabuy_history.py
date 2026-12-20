from __future__ import annotations

import pytest

from mabuy import store
from mabuy.engine import Params, build_response, run_backtest

_HAS_DATA = None


def _has_data() -> bool:
    global _HAS_DATA
    if _HAS_DATA is None:
        try:
            _HAS_DATA = bool(store.summary("H00151"))
        except Exception:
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
    assert abs(m["max_lock_years"] - 6.6) < 0.2  # 2008-05-21 → 2014-12-23 单笔锁定
    assert abs(m["worst_trough"] + 0.571) < 5e-3  # 期间浮亏 -57.1%

    out2 = build_response(run_backtest(bars, Params(ma=125, exit_rule="target", target_pct=10.0, cost=0.0003)))
    assert out2["metrics"]["n_trades"] == 17
    assert abs(out2["metrics"]["mdd"] + 0.660) < 5e-3

    # 硬止损 -20%: MDD 收窄到 -38.6%, 但最长水下期反而拉长到 10.8 年(止损悖论)
    out3 = build_response(
        run_backtest(bars, Params(ma=250, exit_rule="target", target_pct=10.0, hard_stop_pct=20.0, cost=0.0003))
    )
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
