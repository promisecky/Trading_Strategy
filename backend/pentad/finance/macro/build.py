"""宏观事实回填：由 ETF 日线 + 沪深300 重建 `fact_macro_daily`。

只写 fact_macro_*，不触碰策略/账本表。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

import pandas as pd

from pentad.core.contracts import BREADTH_THRESHOLD, UP_RATIO_MA_WINDOW
from pentad.finance.allweather.data.theme_flow import build_theme_share_growth_series
from pentad.finance.allweather.engine.factors.volatility import compute_vol20_series
from pentad.finance.calendar_api import get_calendar_reader
from pentad.finance.macro import split_facts
from pentad.finance.macro.data import store as analytics_repo
from pentad.finance.macro.indicator import build_up_ratio_ma10_map
from pentad.finance.macro.snapshot import equity_codes as _equity_codes


def rebuild_macro(conn: sqlite3.Connection, start: str = "2015-01-01", end: str | None = None) -> dict[str, Any]:
    analytics_repo.ensure_schema(conn)
    latest = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()[0]
    if not latest:
        return {"rows": 0}
    end = end or latest
    codes = _equity_codes(conn)
    # 只取 start 前约 320 个交易日做滚动窗口；这样增量刷新不会每次 pivot 2013 年至今。
    calendar = get_calendar_reader().trading_days(None, start)
    data_start = (
        "2013-01-01"
        if start <= "2015-01-01"
        else calendar[max(0, len(calendar) - 321)] if calendar else "2013-01-01"
    )
    raw = pd.read_sql(
        "SELECT code, date, close FROM etf_daily WHERE date >= ? AND close > 0",
        conn,
        params=(data_start,),
    )
    raw["date"] = pd.to_datetime(raw.date)
    raw = raw[raw.code.isin(codes)]
    close = raw.pivot(index="date", columns="code", values="close").sort_index().ffill()
    # 只有当天真有 K 线的标的才进入广度分母；不能用 ffill 后的陈旧收盘无限计数。
    bar_mask = (
        raw.assign(_bar=1)
        .pivot(index="date", columns="code", values="_bar")
        .sort_index()
        .reindex(index=close.index, columns=close.columns)
        .fillna(0)
        .astype(bool)
    )
    ma60 = close.rolling(60).mean()
    valid = ma60.notna() & bar_mask
    breadth = ((close > ma60) & valid).sum(axis=1) / valid.sum(axis=1).replace(0, pd.NA)
    breadth = pd.to_numeric(breadth, errors="coerce").dropna()
    # 当日和前一交易日都必须有真实 K 线；停牌期间的陈旧收盘不能算成 0% 涨跌。
    ret1 = close.pct_change()
    ret1_valid = ret1.notna() & valid & bar_mask.shift(1, fill_value=False)
    ret1_up = ((ret1 > 0) & ret1_valid).sum(axis=1)
    ret1_down = ((ret1 < 0) & ret1_valid).sum(axis=1)
    ret1_flat = ((ret1 == 0) & ret1_valid).sum(axis=1)
    ret1_n = ret1_valid.sum(axis=1)
    ret1_median = ret1.where(ret1_valid).median(axis=1)

    idx = pd.read_sql(
        "SELECT date, close FROM index_daily WHERE code = '000300' AND date >= ?",
        conn,
        params=(data_start,),
    )
    idx["date"] = pd.to_datetime(idx.date)
    hs = idx.set_index("date").close.sort_index()
    hs_ma = hs.rolling(250).mean()
    idx_closes = {
        day.strftime("%Y-%m-%d"): float(close)
        for day, close in hs.items()
        if pd.notna(close) and float(close) > 0
    }
    vol_dates, vols = compute_vol20_series(idx_closes)
    vol_by_date = dict(zip(vol_dates, vols))
    calendar_dates = [
        str(row[0])[:10]
        for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
    ]
    if not calendar_dates:
        calendar_dates = sorted(
            {day.strftime("%Y-%m-%d") for day in breadth.index}
            | {day.strftime("%Y-%m-%d") for day in hs.index}
        )
    theme_growth_by_date = build_theme_share_growth_series(conn, calendar_dates)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for day, value in breadth.items():
        if day < pd.Timestamp(start) or day > pd.Timestamp(end):
            continue
        hs_close = hs.get(day)
        hs_ma250 = hs_ma.get(day)
        # 指数当日收盘未发布时不能落事实：缺数据不等于风险解除，等下一次重建再补。
        if pd.isna(hs_close):
            continue
        day_text = day.strftime("%Y-%m-%d")
        below = bool(pd.notna(hs_ma250) and hs_close < hs_ma250)
        valid_n = int(ret1_n.loc[day])
        up_n = int(ret1_up.loc[day])
        down_n = int(ret1_down.loc[day])
        flat_n = int(ret1_flat.loc[day])
        median_ret1 = ret1_median.loc[day]
        rows.append(
            {
                "signal_date": day_text,
                "hs300_close": None if pd.isna(hs_close) else round(float(hs_close), 4),
                "hs300_ma250": None if pd.isna(hs_ma250) else round(float(hs_ma250), 4),
                "hs300_below_ma250": below,
                "breadth60": round(float(value), 4),
                "breadth_threshold": BREADTH_THRESHOLD,
                "risk_condition": bool(value < BREADTH_THRESHOLD and below),
                "ret1_valid": valid_n,
                "ret1_up": up_n,
                "ret1_down": down_n,
                "ret1_flat": flat_n,
                "ret1_up_ratio": round(up_n / valid_n, 6) if valid_n else None,
                "ret1_down_ratio": round(down_n / valid_n, 6) if valid_n else None,
                "ret1_flat_ratio": round(flat_n / valid_n, 6) if valid_n else None,
                "median_ret1": None if pd.isna(median_ret1) else round(float(median_ret1), 6),
                "up_ratio_ma10": None,
                "hs300_vol20": vol_by_date.get(day_text),
                "theme_share_growth20": theme_growth_by_date.get(day_text),
                "generated_at": now,
            }
        )
    # 10日均上涨：复用范围开始前最近 N-1 条已落库宏观事实，再与本次新行拼接计算。
    prior_rows = conn.execute(
        "SELECT signal_date, ret1_up_ratio FROM fact_macro_daily WHERE signal_date < ? "
        "ORDER BY signal_date DESC LIMIT ?",
        (str(start)[:10], UP_RATIO_MA_WINDOW - 1),
    ).fetchall()
    ratio_rows = [
        (str(row[0])[:10], row[1]) for row in reversed(prior_rows)
    ] + [(row["signal_date"], row["ret1_up_ratio"]) for row in rows]
    ratio_map = build_up_ratio_ma10_map(ratio_rows)
    for row in rows:
        row["up_ratio_ma10"] = ratio_map.get(row["signal_date"])
    # 旧版本在指数缺失时写过 risk=false 的脏行；范围重建时一并清掉，避免继续被当成“风险解除”。
    with conn:
        conn.execute(
            "DELETE FROM fact_macro_daily WHERE signal_date BETWEEN ? AND ? AND hs300_close IS NULL",
            (start, str(end)[:10]),
        )
    written = analytics_repo.replace_macro(conn, rows)
    split_result = split_facts.rebuild_split_facts(conn, start=start, end=end)
    return {
        "rows": written,
        "start": start,
        "end": end,
        "split_rows": split_result["rows"],
        "split_events": split_result["events"],
    }


def backfill_up_ratio_ma10(conn: sqlite3.Connection) -> dict[str, Any]:
    """按已落库 ret1_up_ratio 重算全部 fact_macro_daily.up_ratio_ma10（重建/迁移补数）。"""
    analytics_repo.ensure_schema(conn)
    rows = conn.execute(
        "SELECT signal_date, ret1_up_ratio FROM fact_macro_daily ORDER BY signal_date"
    ).fetchall()
    ratio_map = build_up_ratio_ma10_map(
        (str(row[0])[:10], row[1]) for row in rows
    )
    with conn:
        conn.executemany(
            "UPDATE fact_macro_daily SET up_ratio_ma10=? WHERE signal_date=?",
            [(value, day) for day, value in ratio_map.items()],
        )
    return {"rows": len(ratio_map)}
