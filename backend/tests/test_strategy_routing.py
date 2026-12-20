"""从页面与组合共用入口验证分位传递，覆盖 A500 信号反向和红利极冷路径被覆盖。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta

from base.analysis.strategy.reference import map_reference
from base.analysis.strategy.router import compute_trades


def _row(i: int, close: float) -> dict:
    return {
        "date": (date(2024, 10, 15) + timedelta(days=i)).isoformat(),
        "close_price": close,
        "price_position": 50.0,
        "trade_direction": "NEUTRAL",
        "share_prob": 10.0,
        "change_pct": 0.0,
        "volume_ratio": 0.8,
        "volume": 100,
    }


def _reference() -> list[dict]:
    ref = [_row(i, round(3.6 - 0.003 * i, 4)) for i in range(270)]
    ref.extend([_row(270, 2.79), _row(271, 2.90), _row(272, 3.10)])
    ref[270].update(price_position=5, share_prob=90, change_pct=-3)
    ref[272]["change_pct"] = 3.9
    return ref


def test_a500_uses_same_reference_signal_without_mutating_inputs() -> None:
    ref = _reference()
    target = [_row(270, 1.0), _row(271, 1.05), _row(272, 1.1)]
    frozen = deepcopy((ref, target))
    low = {ref[270]["date"]: {"percentile": 5}}
    reference = compute_trades("510300", ref, t_pct=low, m_pct=low)["trades"]
    assert [t["action"] for t in reference] == ["BUY", "SELL"]
    assert not compute_trades("510300", ref)["trades"]
    result = compute_trades("159352", target, hs300_rows=ref, t_pct=low, m_pct=low)
    assert [(t["date"], t["action"]) for t in result["trades"]] == [(t["date"], t["action"]) for t in reference]
    assert [t["price"] for t in result["trades"]] == [1.0, 1.1]
    assert result["metrics"]["total_return_pct"] == 10
    assert (ref, target) == frozen


def test_a500_empty_reference_and_missing_buy() -> None:
    ref = _reference()
    low = {ref[270]["date"]: {"percentile": 5}}
    target = [_row(272, 1.1)]
    for data in (None, ref):
        result = compute_trades("159352", target, hs300_rows=data, t_pct=low, m_pct=low)
        assert not result["trades"]
        assert not result["holding"]


def test_dividend_cold_path_reads_percentile_once() -> None:
    rows = [_row(i, 1.0) for i in range(30)]
    rows[-1].update(price_position=35, trade_direction="ACCUMULATE")
    d = rows[-1]["date"]
    for percentile, expected in [(4, 1), (10, 1), (11, 0), (None, 0)]:
        res = compute_trades("515080", rows, t_pct={d: {"percentile": percentile}})
        assert len(res["trades"]) == expected
        if expected:
            assert "极冷吸筹" in res["trades"][0]["reason"]
    assert "_tp" not in rows[-1]


def test_reference_skips_invalid_price_without_fabricating_a_trade() -> None:
    rows = [_row(i, p) for i, p in enumerate([1.0, float("nan"), 1.1, 1.2, 0.0])]
    signals = [{"date": row["date"], "action": "SELL" if i % 2 else "BUY"} for i, row in enumerate(rows)]
    result = map_reference("588200", rows, signals, "映射")
    assert [t["price"] for t in result["trades"]] == [1.0, 1.2]
    assert not result["holding"]
    open_round = map_reference("588200", rows, signals[:2], "映射")
    assert open_round["holding"]
    assert open_round["metrics"]["total_return_pct"] == 20


def test_default_can_exit_after_earlier_confirmation_despite_missing_ranks() -> None:
    rows = [_row(i, 1.0) for i in range(11)]
    rows[0].update(price_position=20, trade_direction="ACCUMULATE")
    rows[1].update(price_position=80, trade_direction="DISTRIBUTE")
    rows[-1].update(price_position=None, trade_direction="DISTRIBUTE")
    turnover = {r["date"]: {"percentile": 10} for r in rows}
    margin = {rows[1]["date"]: {"percentile": 90}}
    assert len(compute_trades("159842", rows, t_pct=turnover)["trades"]) == 1
    result = compute_trades("159842", rows, t_pct=turnover, m_pct=margin)
    assert [t["action"] for t in result["trades"]] == ["BUY", "SELL"]
    assert result["trades"][-1]["reason"].count("缺失") == 2
