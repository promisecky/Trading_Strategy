from __future__ import annotations

import math

from value.backtest import _buy_blocked, _sell_blocked


def _row(o, h=None, l=None):
    return {"open": o, "high": h if h is not None else o, "low": l if l is not None else o}


def test_sell_blocked_main_board():
    # 主板 10%: 昨收 10.00 → 跌停 9.00
    assert _sell_blocked("600000", "2024-01-02", _row(9.0), 10.0)  # 一字跌停
    assert not _sell_blocked("600000", "2024-01-02", _row(9.0, h=9.5), 10.0)  # 开盘触停但开板 → 可成交
    assert not _sell_blocked("600000", "2024-01-02", _row(9.01), 10.0)  # 未触停
    assert not _sell_blocked("600000", "2024-01-02", _row(9.5), None)  # 无昨收(首日) → 不拦


def test_sell_blocked_rounding():
    # 跌停价四舍五入到分: 昨收 7.77 → 7.77×0.9=6.993 → 6.99
    assert _sell_blocked("600000", "2024-01-02", _row(6.99), 7.77)
    assert not _sell_blocked("600000", "2024-01-02", _row(7.00), 7.77)


def test_buy_blocked_main_board():
    assert _buy_blocked("600000", "2024-01-02", _row(11.0), 10.0)  # 一字涨停
    assert not _buy_blocked("600000", "2024-01-02", _row(11.0, l=10.5), 10.0)  # 开板可成交
    assert not _buy_blocked("600000", "2024-01-02", _row(10.99), 10.0)


def test_limit_rate_board_and_era():
    # 科创板 20%
    assert not _sell_blocked("688001", "2024-01-02", _row(9.0), 10.0)  # -10% 未触科创跌停(8.00)
    assert _sell_blocked("688001", "2024-01-02", _row(8.0), 10.0)
    # 创业板: 2020-08-24 前 10%, 后 20%
    assert _sell_blocked("300001", "2020-08-21", _row(9.0), 10.0)
    assert not _sell_blocked("300001", "2020-08-25", _row(9.0), 10.0)
    assert _sell_blocked("300001", "2020-08-25", _row(8.0), 10.0)


def test_cost_functions():
    from value.backtest import _sell_cost_rate

    assert math.isclose(_sell_cost_rate("2023-08-25"), (2.5 + 10.0) / 1e4)
    assert math.isclose(_sell_cost_rate("2023-08-28"), (2.5 + 5.0) / 1e4)
    assert math.isclose(_sell_cost_rate("2026-01-01"), (2.5 + 5.0) / 1e4)
