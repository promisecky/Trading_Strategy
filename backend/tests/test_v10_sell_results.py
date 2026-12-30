from __future__ import annotations

import pytest

from portfolio.analysis.focus.profiles import Asset
from portfolio.v10.analysis.sell_results import realized_sales


def test_cost_after_split_and_dividend_with_same_day_independent_batch() -> None:
    dates = [f"2025-06-{day:02}" for day in (3, 4, 5, 6)]
    main, add = "512100", "512100+"
    bars: dict[str, dict] = {dates[1]: {"dps": 0.02}, dates[2]: {"split": 0.675, "rounding": "ceil"}}
    assets = {code: Asset(code, bars, {}, {}) for code in (main, add)}
    fills = [
        (0, main, "BUY", 100, 1.0, 5, 0),
        (1, main, "BUY", 200, 1.5, 5, 0),
        (1, add, "BUY", 100, 1.1, 5, 1),
        (2, main, "SELL", 100, 1.5, 5, 0),
        (3, main, "SELL", 103, 2.5, 5, 0),
        (3, add, "SELL", 68, 2.0, 5, 1),
    ]
    trades = [
        {"date": dates[day], "code": code, "action": side, "quantity": qty, "price": price, "fee": fee, "sequence": seq}
        for day, code, side, qty, price, fee, seq in fills
    ]
    ledger = [{"units": u} for u in ({main: 100}, {main: 300, add: 100}, {main: 103, add: 68}, {})]
    result = realized_sales({"dates": dates, "ledger": ledger, "trades": trades}, assets)
    first, last, extra = result.values()
    cost = 410 * 100 / 203
    assert first == pytest.approx(
        {
            "cost": cost,
            "net_proceeds": 145,
            "dividend": 2 * 100 / 203,
            "profit": 145 + 2 * 100 / 203 - cost,
            "return_pct": 100 * (145 + 2 * 100 / 203 - cost) / cost,
        }
    )
    assert first["cost"] + last["cost"] == pytest.approx(410)
    assert first["profit"] + last["profit"] == pytest.approx(-10.5)
    assert extra == pytest.approx(
        {"cost": 115, "net_proceeds": 131, "dividend": 0, "profit": 16, "return_pct": 100 * 16 / 115}
    )
