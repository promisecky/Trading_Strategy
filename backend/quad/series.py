"""前复权图表和回测序列统一截取，保持交易日索引对齐。"""

from quad.engine import Indicators, Result


def build_series(bars: list[dict], ind: Indicators, res: Result, first_i: int) -> dict:
    k = 1.0 / (bars[-1].get("factor") or 1.0)
    dates = res.dates
    eq, bh = res.equity, []
    closes = [b["close"] for b in bars]
    base = closes[first_i] if first_i < len(closes) else 1.0
    bh = [1.0 if i < first_i else closes[i] / base for i in range(len(bars))]
    dd, dd_bh = [], []
    peak = peak_bh = 1.0
    for i in range(len(bars)):
        peak = max(peak, eq[i])
        peak_bh = max(peak_bh, bh[i])
        dd.append(round((eq[i] / peak - 1) * 100, 3))
        dd_bh.append(round((bh[i] / peak_bh - 1) * 100, 3))

    def cut(vals: list, nd: int = 4) -> list:
        return [None if v is None else round(v, nd) for v in vals[first_i:]]

    def padded(vals: list, nd: int = 4) -> list:
        """估值型标的的慢线/斜率为空序列 → 补 None 保证与 dates 等长。"""
        return cut(list(vals) + [None] * (len(bars) - len(vals)), nd)

    return {
        "dates": dates[first_i:],
        "open": cut([b["open"] * k for b in bars]),
        "high": cut([b["high"] * k for b in bars]),
        "low": cut([b["low"] * k for b in bars]),
        "close": cut([b["close"] * k for b in bars]),
        "raw_close": [b["raw_close"] for b in bars[first_i:]],
        "ma_fast": cut([None if v is None else v * k for v in ind.ma_fast]),
        "ma_slow": padded([None if v is None else v * k for v in ind.ma_slow]),
        "slope": padded(ind.slope, 6),
        "pb": [None if not s else s["pb"] for s in ind.pb][first_i:],
        "pb_pct": [None if not s else round(s["pct"], 4) for s in ind.pb][first_i:],
        "pb_asof": [None if not s else s["asof"] for s in ind.pb][first_i:],
        "equity": [round(v, 6) for v in eq[first_i:]],
        "bh": [round(v, 6) for v in bh[first_i:]],
        "drawdown": dd[first_i:],
        "bh_drawdown": dd_bh[first_i:],
        "in_pos": res.in_pos[first_i:],
        "below_run": ind.below_run[first_i:],
        "armed_count": res.armed_count[first_i:],
        "atr": padded([None if v is None else v * k for v in ind.atr]),
        "vol60": padded(ind.vol, 4),
    }
