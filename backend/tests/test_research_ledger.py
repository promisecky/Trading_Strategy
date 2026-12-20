"""账户与复权的反例。固定期望值按交易流水手算，不使用被测引擎生成金标准。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from portfolio.analysis.research.ledger import Terms, replay
from portfolio.analysis.research.prices import continuous
from portfolio.analysis.research.rounds import audit_rounds

FREE = Terms(capital=Decimal(1000), fee=Decimal(0), minimum=Decimal(0))
DAYS = ["2026-07-20", "2026-07-21", "2026-07-22", "2026-07-23", "2026-07-24"]
SIGNALS = [{"date": DAYS[0], "action": "BUY"}, {"date": DAYS[1], "action": "SELL"}]


def _bars(*prices: float) -> list[dict]:
    return [
        {
            "date": day,
            "open": p,
            "high": p + 0.01,
            "low": p - 0.01,
            "close": p,
            "volume": 1000,
            "check_open": p,
            "check_close": p,
        }
        for day, p in zip(DAYS, prices)
    ]


def test_buy_and_sell_on_next_open_with_minimum_and_lots() -> None:
    bars = _bars(1.0, 2.0, 3.0)
    bars[1].update(close=2.2, high=2.3, check_close=2.2)
    out = replay(bars, SIGNALS, DAYS[:3], Terms(capital=Decimal(1000)))
    # 万五低于 5 元，500 份买不起。首日没有成交，第二天 195+400×2.2，第三天 195+1200-5。
    assert list(out["nav"].values()) == pytest.approx([1.0, 1.075, 1.39])
    assert [t["quantity"] for t in out["fills"]] == [400, 400]
    assert out["units"] == 0


def test_price_split_does_not_compound_artificial_gain() -> None:
    bars = _bars(6.0, 2.0, 2.0)
    bars[1]["split"] = 3
    assert [b["close"] for b in continuous(bars)] == [6.0, 6.0, 6.0]
    out = replay(bars, [], DAYS[:3], FREE, passive=True)
    assert out["units"] == 300
    assert list(out["nav"].values()) == [1.0, 1.0, 1.0]
    assert replay(bars, SIGNALS[:1], DAYS[:3], FREE)["units"] == 500


def test_dividends_not_spendable_until_after_pay_date() -> None:
    bars = _bars(1.0, 1.0, 0.8, 0.8, 0.8)
    bars[2].update(dps=0.2, pay_date=DAYS[3])
    assert [b["close"] for b in continuous(bars)] == [1.0] * 5
    # 除息日开盘卖出保留股息，到账日开盘只能动用 800 元，下一日可用 1000 元。
    for signal_idx, qty in [(2, 1000), (3, 1200)]:
        orders = [*SIGNALS, {"date": DAYS[signal_idx], "action": "BUY"}]
        result = replay(bars, orders, DAYS, FREE)
        assert list(result["nav"].values()) == [1.0] * 5
        assert result["units"] == qty
    new = replay(bars, [{"date": DAYS[1], "action": "BUY"}], DAYS, FREE)
    assert list(new["nav"].values()) == [1.0] * 5
    assert replay(bars, SIGNALS, DAYS[:3], FREE)["receivable"] == 200.0


def test_window_and_delay_never_fill_on_signal_day() -> None:
    bars = _bars(1.0, 2.0, 3.0)
    out = replay(bars, SIGNALS, DAYS[:3], Terms(delay=2))
    assert len(out["fills"]) == 1 and out["fills"][0]["date"] == DAYS[2]
    assert replay(bars, SIGNALS, DAYS[1:3], FREE)["fills"] == []
    assert replay(bars, SIGNALS, DAYS[:1], FREE)["fills"] == []
    with pytest.raises(ValueError):
        Terms(delay=0)


@pytest.mark.parametrize(
    "patch",
    [
        {"high": 0.01},
        {"volume": 0},
        {"close": float("nan")},
        {"check_open": 1.2},
        {"check_close": None},
        {"dps": 1.0},
        {"split": 0},
        {"split": -1},
        {"dps": 0.1, "pay_date": DAYS[0]},
        {"low": 1.0, "high": 1.0},
    ],
)
def test_corrupt_data_cannot_generate_performance(patch: dict) -> None:
    bars = _bars(1.0, 1.0, 1.0)
    bars[1].update(patch)
    with pytest.raises(ValueError):
        replay(bars, SIGNALS, DAYS[:3], FREE)


def test_bad_calendar_or_conflicting_signals_abort() -> None:
    bars = _bars(1.0, 1.0, 1.0)
    for calendar in ([], DAYS[:4], DAYS[:2] + DAYS[:2], DAYS[2::-1]):
        with pytest.raises(ValueError):
            replay(bars, SIGNALS, calendar, FREE)
    for orders in (
        SIGNALS[::-1],
        SIGNALS * 2,
        [SIGNALS[0], {"date": DAYS[1], "action": "BUY"}],
        [{**SIGNALS[0], "weight": 1.1}],
    ):
        with pytest.raises(ValueError):
            replay(bars, orders, DAYS[:3], FREE)


def test_weight_and_nonstandard_split_require_affordable_whole_units() -> None:
    bars = _bars(1.0, 1.0, 1.0)
    result = replay(bars, [{**SIGNALS[0], "weight": 0.55}], DAYS[:3], FREE)
    assert result["units"] == 500
    bars[2]["split"] = 0.36555
    with pytest.raises(ValueError, match="取整"):
        replay(bars, SIGNALS, DAYS[:3], FREE)


def test_waves_end_at_exit_open_and_tail_is_censored() -> None:
    bars = _bars(1, 0.92, 1, 0.9, 1)
    fills = [{"date": DAYS[0], "action": "BUY"}, {"date": DAYS[-1], "action": "SELL"}]
    review = audit_rounds(bars, DAYS, fills, [1.0, 0.92, 1, 0.9, 0.95])[0]
    assert review["account_return_pct"] == -5
    assert review["underlying_mdd_10_pct"] is None
    assert review["waves"] == [{"peak": DAYS[0], "trough": DAYS[1], "rebound": DAYS[2]}]


def test_ten_sessions_include_entry_open_but_exclude_session_eleven() -> None:
    dates = [f"2026-01-{i:02d}" for i in range(1, 12)]
    bars = [{"date": d, "open": 10, "close": 9} for d in dates]
    bars[10]["close"] = 1
    fills = [{"date": dates[0], "action": "BUY"}]
    review = audit_rounds(bars, dates, fills, [0.9] * 10 + [0.1])[0]
    assert review["underlying_mdd_10_pct"] == -10
    assert review["account_return_pct"] == -90
    assert review["exit"] is None
    with pytest.raises(ValueError, match="错位"):
        audit_rounds(bars, dates, fills, [1.0])
