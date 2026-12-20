"""对成交后的价格路径做事后审计。漏掉波段和买后回撤仅用于诊断，不能输入信号。"""

from __future__ import annotations

from math import isclose

HORIZON = 10  # 自买入开盘起，连续十个交易日收盘
WAVE = 0.08  # 按项目约定，持仓期高点回撤和后续反弹均至少 8%
PERCENT = 100


def _drawdown(opening: float, bars: list[dict]) -> float | None:
    if len(bars) < HORIZON:
        return None
    peak = opening
    worst = 0.0
    for bar in bars:
        peak = max(peak, bar["close"])
        worst = min(worst, bar["close"] / peak - 1)
    return round(PERCENT * worst, 3)


def _reached(change: float) -> bool:
    return change >= WAVE or isclose(change, WAVE, rel_tol=1e-12)


def _waves(path: list[dict]) -> list[dict]:
    """只看持有期间可观测的收盘，不计卖出当日收盘。确认反弹后重新寻找峰值。"""
    peak = trough = path[0]
    falling = False
    waves = []
    for bar in path[1:]:
        if not falling and bar["close"] >= peak["close"]:
            peak = trough = bar
        elif bar["close"] < trough["close"]:
            trough = bar
            falling = _reached(1 - trough["close"] / peak["close"])
        elif falling and _reached(bar["close"] / trough["close"] - 1):
            waves.append({"peak": peak["date"], "trough": trough["date"], "rebound": bar["date"]})
            peak = trough = bar
            falling = False
    return waves


def audit_rounds(bars: list[dict], dates: list[str], fills: list[dict], nav: list[float]) -> list[dict]:
    """区间收益含双边成本及分红，未平仓记至终点。十日观察独立于卖点，尾部不足十日返回空。"""
    index = {d: i for i, d in enumerate(dates)}
    window = [b for b in bars if dates[0] <= b["date"] <= dates[-1]]
    if [b["date"] for b in window] != dates or len(dates) != len(nav):
        raise ValueError("交易日历与复盘行情或净值错位")
    rounds = []
    for i, entry in enumerate(fills):
        if entry["action"] != "BUY":
            continue
        sell_date = fills[i + 1]["date"] if i + 1 < len(fills) else None
        start = index[entry["date"]]
        end = index[sell_date] if sell_date else len(dates)
        initial = nav[start - 1] if start else 1.0
        final = nav[end] if sell_date else nav[-1]
        rounds.append(
            {
                "entry": entry["date"],
                "exit": sell_date,
                "account_return_pct": round(PERCENT * (final / initial - 1), 3),
                "underlying_mdd_10_pct": _drawdown(window[start]["open"], window[start : start + HORIZON]),
                "waves": _waves(window[start:end]),
            }
        )
    return rounds
