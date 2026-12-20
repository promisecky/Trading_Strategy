"""从已生效的价格和滞后份额生成信号输入，供生产组合与冻结回放共用。份额缺口不跨日求差。"""

from __future__ import annotations

from math import isfinite

from base.config import SHARE_WINDOW, VOLUME_MA_WINDOW
from portfolio.analysis.research.prices import continuous
from resonance.analysis.composite import analyze_single_etf, calc_composite_probability
from resonance.analysis.factors import calc_share_probability_dual


def _flow(bars: list[dict], bound: float | None) -> list[dict]:
    """份额不跨缺口求差。申赎窗口不全时，允许用概率上下界挑战通用路径。"""
    history: list[float] = []
    result = []
    for b in bars:
        shares = b.get("shares")
        if shares is not None and (not isfinite(shares) or shares <= 0):
            raise ValueError(f"{b['date']} 非正或无效份额")
        if "share_ratio" in b:
            ratio = b["share_ratio"]
            if not isfinite(ratio) or ratio <= 0:
                raise ValueError("份额折算异常")
            history = [h * ratio for h in history]
        delta = shares - history[-1] if shares and history else None
        pct = round(delta / history[-1] * 100, 4) if delta is not None else None
        strength = calc_share_probability_dual(pct, shares, history, SHARE_WINDOW)
        prob = round(strength, 1) if strength is not None else None
        incomplete = not shares or len(history) < SHARE_WINDOW
        if incomplete and bound is not None:
            prob = bound
        result.append(
            {
                "shares_yi": shares,
                "shares_delta_pct": pct,
                "shares_delta_yi": round(delta, 4) if delta is not None else None,
                "share_prob": prob,
                "incomplete": incomplete,
            }
        )
        history = (history + [shares])[-SHARE_WINDOW:] if shares else []
    return result


def signal_rows(code: str, raw: list[dict], market: dict, lag: int, bound: float | None) -> list[dict]:
    prices = continuous(raw)
    index = [market[b["date"]] for b in prices]
    flows = _flow(raw, bound)
    if len(prices) < VOLUME_MA_WINDOW:
        # 截断重放遇到刚上市的品种时不应中断其他账户，未满足基础预热时此品种无信号。
        return []
    out = []
    for i, b in enumerate(prices):
        flow = flows[i - lag] if i >= lag else {}
        row = analyze_single_etf(prices, index, flow.get("shares_delta_pct"), i)
        if not row:
            raise ValueError(f"{code} {b['date']} 共振指标缺失")
        row.update(flow, code=code, close_price=b["close"], open_price=b["open"])
        row["composite_prob"] = calc_composite_probability(
            row["vol_prob"], row["dir_prob"], row.get("share_prob"), row["price_position"]
        )
        out.append(row)
    return out
