"""参考 ETF 只决定方向与日期，目标 ETF 提供价格。缺失一腿时跳过孤立信号。"""

from __future__ import annotations

from math import isfinite

from base.analysis.strategy.metrics import calc_round_metrics


def map_reference(code: str, rows: list[dict], signals: list[dict], reason: str) -> dict:
    """按升序价格映射，仅接受有有效价格且方向交替的买卖点，不填造停牌价。"""
    prices = {}
    for row in rows:
        close = row.get("close_price")
        if close is not None and isfinite(close) and close > 0:
            prices[row["date"]] = close

    trades = []
    holding = False
    for signal in signals:
        day = signal["date"]
        expected = "SELL" if holding else "BUY"
        if day in prices and signal["action"] == expected:
            trades.append({"date": day, "action": expected, "price": prices[day], "reason": reason})
            holding = not holding
    last = next(reversed(prices.values()), 0.0)
    return {
        "code": code,
        "trades": trades,
        "metrics": calc_round_metrics(trades, last, float(holding)),
        "holding": holding,
    }
