from __future__ import annotations

from mabuy.config import (
    OUTLIER_PP,
)


def _sanitize(raw: list[dict], qfq: list[dict], px_close: dict[str, float]) -> tuple[set[int], list[str]]:
    """剔除脏K线: 非法价, 或与跟踪指数同区间涨跌偏离 >15pp(与上一根有效K线比)。"""
    drop: set[int] = set()
    why: list[str] = []
    qmap = {q["date"]: q["close"] for q in qfq}
    last_good: int | None = None
    for i, r in enumerate(raw):
        if r["close"] <= 0 or r["open"] <= 0 or r["high"] < r["low"] or r["high"] <= 0:
            drop.add(i)
            why.append(f"{r['date']} 非法价格 close={r['close']} high={r['high']} low={r['low']}")
            continue
        if last_good is None:
            last_good = i
            continue
        g = raw[last_good]
        r_etf = r["close"] / g["close"] - 1
        pe, pp = px_close.get(r["date"]), px_close.get(g["date"])
        if pe and pp and abs(r_etf - (pe / pp - 1)) > OUTLIER_PP:
            drop.add(i)
            why.append(
                f"{r['date']} raw {g['close']}({g['date']})→{r['close']} ({r_etf * 100:+.1f}%) "
                f"但跟踪指数同期 {((pe / pp - 1) * 100):+.1f}% → 源数据错误, 剔除"
            )
            continue
        last_good = i
    neg_qfq = sum(1 for d, q in qmap.items() if q <= 0)
    if neg_qfq:
        why.append(f"提示: {neg_qfq} 个交易日腾讯 qfq 为负 — 减法复权在深跌期的合法产物, 不剔除")
    return drop, why


def _build_tr(raw: list[dict], divs: list[dict], drop: set[int]) -> list[dict]:
    """等比后复权(锚定首日 factor=1): TR = raw × 累积分红再投资因子。"""
    dps_by_date = {d["date"]: d["dps"] for d in divs}
    factor, prev_close, out = 1.0, None, []
    for i, r in enumerate(raw):
        if i in drop:
            continue
        dps = dps_by_date.get(r["date"])
        if dps and prev_close and prev_close > dps:
            factor *= prev_close / (prev_close - dps)
        out.append(
            {
                "date": r["date"],
                "open": r["open"] * factor,
                "high": r["high"] * factor,
                "low": r["low"] * factor,
                "close": r["close"] * factor,
                "raw_open": r["open"],
                "raw_high": r["high"],
                "raw_low": r["low"],
                "raw_close": r["close"],
                "factor": factor,
                "volume": r["volume"],
                "dps": dps,
            }
        )
        prev_close = r["close"]
    return out


# ---------------------------------------------------------------- 中证官网(指数)


def _rebuild_tr_ohlc(tr_bars: list[dict], px_bars: list[dict]) -> int:
    """全收益指数只有收盘价 → 用同日价格指数日内形态等比重建 OHLC(收盘不变)。"""
    pxm = {b["date"]: b for b in px_bars}
    fixed = 0
    for b in tr_bars:
        p = pxm.get(b["date"])
        if p and p.get("pe"):
            b["pe"] = p["pe"]
        degen = abs(b["high"] - b["low"]) < 1e-9 and abs(b["open"] - b["close"]) < 1e-9
        if not degen or not p or p["close"] <= 0 or p["high"] <= 0:
            continue
        f = b["close"] / p["close"]
        b["open"], b["high"], b["low"] = p["open"] * f, p["high"] * f, p["low"] * f
        for k in ("raw_open", "raw_high", "raw_low"):
            b[k] = b[k.replace("raw_", "")]
        b["ohlc_synthetic"] = 1
        fixed += 1
    return fixed


# ---------------------------------------------------------------- 入库编排
