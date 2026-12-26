"""宏观历史序列（图表用）。"""

from __future__ import annotations

from typing import Any

from pentad.finance.macro import regime as macro_regime


def macro_history(
    conn: Any,
    start: str | None = None,
    end: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if start:
        clauses.append("signal_date >= ?")
        params.append(start)
    if end:
        clauses.append("signal_date <= ?")
        params.append(end)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    daily_where = where.replace("signal_date", "m.signal_date")
    macro_rows = conn.execute(
        "SELECT m.signal_date, m.hs300_close, m.hs300_ma250, m.hs300_below_ma250, m.breadth60, "
        "m.breadth_threshold, m.risk_condition, m.ret1_valid, m.ret1_up, m.ret1_down, m.ret1_flat, "
        "m.ret1_up_ratio, m.ret1_down_ratio, m.ret1_flat_ratio, m.median_ret1, "
        "m.up_ratio_ma10, m.hs300_vol20, m.theme_share_growth20, "
        "s.split_event_count, s.split_etf_count, s.split_event_count_20d, s.split_etf_count_20d, "
        "s.split_ratio_max_20d "
        "FROM fact_macro_daily m LEFT JOIN fact_macro_split_daily s "
        f"ON s.trade_date = m.signal_date {daily_where} ORDER BY m.signal_date",
        params,
    ).fetchall()
    ohlc = {
        str(row["date"])[:10]: dict(row)
        for row in conn.execute(
            "SELECT date, open, high, low, close FROM index_daily WHERE code='000300' ORDER BY date"
        )
    }
    out: list[dict[str, Any]] = []
    for row in macro_rows:
        day = str(row["signal_date"])[:10]
        bar = ohlc.get(day)
        if not bar or bar.get("close") is None:
            continue
        out.append(
            {
                "date": day,
                "open": bar.get("open"),
                "high": bar.get("high"),
                "low": bar.get("low"),
                "close": bar["close"],
                "ma250": row["hs300_ma250"],
                "breadth60": row["breadth60"],
                "threshold": row["breadth_threshold"],
                "risk": bool(row["risk_condition"]),
                "regime": macro_regime.macro_regime(
                    row["hs300_below_ma250"], row["breadth60"], row["breadth_threshold"]
                ),
                "ret1_valid": row["ret1_valid"],
                "ret1_up": row["ret1_up"],
                "ret1_down": row["ret1_down"],
                "ret1_flat": row["ret1_flat"],
                "ret1_up_ratio": row["ret1_up_ratio"],
                "up_ratio_ma10": (
                    row["up_ratio_ma10"] if "up_ratio_ma10" in row.keys() else None
                ),
                "ret1_down_ratio": row["ret1_down_ratio"],
                "ret1_flat_ratio": row["ret1_flat_ratio"],
                "median_ret1": row["median_ret1"],
                "hs300_vol20": row["hs300_vol20"] if "hs300_vol20" in row.keys() else None,
                "theme_share_growth20": (
                    row["theme_share_growth20"]
                    if "theme_share_growth20" in row.keys()
                    else None
                ),
                "split_event_count": (
                    row["split_event_count"] if "split_event_count" in row.keys() else None
                ),
                "split_etf_count": (
                    row["split_etf_count"] if "split_etf_count" in row.keys() else None
                ),
                "split_event_count_20d": (
                    row["split_event_count_20d"]
                    if "split_event_count_20d" in row.keys()
                    else None
                ),
                "split_etf_count_20d": (
                    row["split_etf_count_20d"] if "split_etf_count_20d" in row.keys() else None
                ),
                "split_ratio_max_20d": (
                    row["split_ratio_max_20d"] if "split_ratio_max_20d" in row.keys() else None
                ),
            }
        )
    return out
