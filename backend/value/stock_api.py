from __future__ import annotations

import bisect
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query

from value.backtest import run_backtest
from value.config import (
    DY_LOOKBACK_DAYS,
    IDLE_YIELD_PCT,
    MA_WINDOW,
)
from value.state import _CACHE_TTL, _STOCK_CACHE, _fingerprint, _inputs, _live_state

router = APIRouter()


@router.get("/kline")
def value_kline(code: str = Query(...)):
    """个股K线(含高低/MA120) + 该股在回测中的全部买卖点。"""
    inp = _inputs()
    kl = inp["kline"].get(code)
    if not kl:
        raise HTTPException(status_code=404, detail=f"无 {code} 的K线数据")
    dates = sorted(kl)
    cs_raw = [kl[d]["close"] for d in dates]
    cs_adj = [kl[d].get("aclose") for d in dates]
    # 策略 MA120 在 HFQ 空间计算, 反缩放回 RAW 空间叠加K线(raw_close/ma_display 恒等于 bias)
    ma_adj = _ma_series([a if a else 0.0 for a in cs_adj], 120)
    ma = [round(m * r / a, 3) if m and r and a else None for m, r, a in zip(ma_adj, cs_raw, cs_adj)]
    st = _live_state()
    trades = [t for t in (st.get("trade_log") or []) if t["code"] == code] if st.get("ready") else []
    return {
        "code": code,
        "name": inp["snapshots"].get(code, {}).get("name"),
        "kline": [
            {
                "date": d,
                "open": kl[d]["open"],
                "close": kl[d]["close"],
                "high": kl[d].get("high"),
                "low": kl[d].get("low"),
            }
            for d in dates
        ],
        "ma120": ma,
        "trades": trades,
    }


def _ma_series(closes: list[float], window: int) -> list[float | None]:
    out: list[float | None] = []
    s = 0.0
    for i, v in enumerate(closes):
        s += v
        if i >= window:
            s -= closes[i - window]
        out.append(s / window if i + 1 >= window else None)
    return out


@router.get("/stock_trades")
def value_stock_trades(code: str = Query(...)):
    """个股独立策略视角: 假设全仓只做这一只, 按策略信号规则跑完整历史,
    返回买卖点/往返胜率/累计盈亏(不受组合 5 槽位资金约束)。"""
    fp = _fingerprint()
    now = time.time()
    if _STOCK_CACHE["fp"] != fp or now - _STOCK_CACHE["ts"] >= _CACHE_TTL:
        _STOCK_CACHE.update(ts=now, fp=fp, data={})
    hit = _STOCK_CACHE["data"].get(code)
    if hit is not None:
        return hit
    inp = _inputs()
    kl = inp["kline"].get(code)
    snap = inp["snapshots"].get(code)
    if not kl or not snap:
        raise HTTPException(status_code=404, detail=f"无 {code} 的数据")
    dates = inp["dates"]  # 全量日历(含暖机), 交易自 2018 起 — 与组合回测同口径
    res = run_backtest(
        dates,
        {code: kl},
        {code: snap},
        {code: inp["pe"].get(code, {})},
        IDLE_YIELD_PCT,
        slot_divisor=1,
        start="2018-01-01",
    )
    sells = [t for t in res["trade_log"] if t["action"] == "SELL"]
    wins = sum(1 for t in sells if (t.get("pnl_pct") or 0) > 0)
    total = 1.0
    for t in sells:
        total *= 1 + (t.get("pnl_pct") or 0) / 100
    out = {
        "code": code,
        "name": snap.get("name"),
        "trades": res["trade_log"],
        "round_count": len(sells),
        "win_rate_pct": round(wins / len(sells) * 100, 1) if sells else 0.0,
        "total_return_pct": round((total - 1) * 100, 2) if sells else 0.0,
        "holding": code in res["final"]["positions"],
        "equity": round(res["history"][-1]["equity"], 4) if res["history"] else 1.0,
    }
    _STOCK_CACHE["data"][code] = out
    return out


@router.get("/indicators")
def value_indicators(code: str = Query(...)):
    """选股指标日线序列(与 /kline 同日期轴): PE(TTM)/滚动一年股息率%/距120日线比例(=bias)。"""
    inp = _inputs()
    kl = inp["kline"].get(code)
    if not kl:
        raise HTTPException(status_code=404, detail=f"无 {code} 的K线数据")
    dates = sorted(kl)
    snap = inp["snapshots"].get(code, {})
    pe_map = inp["pe"].get(code, {})
    # 滚动一年股息率: 对每个除权日累计其后 365 天内的贡献, 查询日二分定位, O((n+m)log)
    divs = [d for d in snap.get("dividends", []) if d.get("ex_date") and (d.get("dps") or 0) > 0]
    ex_list = sorted(divs, key=lambda d: d["ex_date"])
    ex_dates = [d["ex_date"] for d in ex_list]
    closes = [kl[d]["close"] for d in dates]  # RAW: 股息率分母用真实成交价
    adj = [kl[d].get("aclose") or kl[d]["close"] for d in dates]  # HFQ: bias 口径
    ma_adj = _ma_series(adj, MA_WINDOW)
    bias: list[float | None] = [round(a / m, 4) if m and a else None for a, m in zip(adj, ma_adj)]
    dy: list[float | None] = []
    pe: list[float | None] = []
    for i, d in enumerate(dates):
        cutoff = (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=DY_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
        lo = bisect.bisect_right(ex_dates, cutoff)
        hi = bisect.bisect_right(ex_dates, d)
        s = sum(ex_list[j]["dps"] for j in range(lo, hi))
        dy.append(round(s / closes[i] * 100, 3) if closes[i] else None)
        v = pe_map.get(d)
        pe.append(round(v, 2) if v is not None else None)
    return {"code": code, "dates": dates, "pe": pe, "dy": dy, "bias": bias}
