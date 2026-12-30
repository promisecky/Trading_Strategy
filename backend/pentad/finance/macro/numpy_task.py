"""宏观事实计算的 NumPy 独立任务：一次装配矩阵，批量重建 fact_macro_daily。

职责边界：
- 只读 L1 原始日线/指数/交易日历/份额拆分事件，写入 `fact_macro_daily` 及客观拆分事实
  `fact_macro_split_daily` / `fact_macro_split_event`（与 `build.rebuild_macro` 同口径）；
- 不读写排名、全天候或原始表，不联网；
- 对外入口 `run_macro_numpy(conn, start, end)` 与 `rebuild_macro_numpy` 等价，
  供 `RepairDerivedData`、CLI 与基准测试单独调用。

与 pandas 版本保持同样的时点/舍入规则：
- close 先按交易日 ffill，但广度分母只统计当日真有 K 线的标的；
- ret1 要求当日和前一交易日都有真实 K 线；
- 沪深300 当日收盘缺失时不落事实；
- 10 日均上涨占比沿用范围前已落库事实；主题份额增长复用已归一的 theme_flow；
- 指数 20 日波动率沿用既有纯函数，避免口径漂移。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

import numpy as np

from pentad.core.contracts import BREADTH_THRESHOLD, UP_RATIO_MA_WINDOW
from pentad.finance.allweather.data.theme_flow import build_theme_share_growth_series
from pentad.finance.allweather.engine.factors.volatility import compute_vol20_series
from pentad.finance.macro import split_facts
from pentad.finance.macro.data import store as analytics_repo
from pentad.finance.macro.indicator import build_up_ratio_ma10_map
from pentad.finance.marketdata_api import is_equity_etf, load_etf_meta

_LOOKBACK_DAYS = 321
_MA_WINDOW = 60
_HS_MA_WINDOW = 250


def _equity_codes(conn: sqlite3.Connection) -> list[str]:
    """与宏观广度共用的权益 ETF 池（按代码升序，与 pivot 列顺序一致）。"""
    return [
        str(row["code"])
        for row in load_etf_meta(conn)
        if is_equity_etf(row.get("fund_type"), row.get("category"), row.get("name"))
    ]


def _trading_days_until(conn: sqlite3.Connection, end: str) -> list[str]:
    return [
        str(row[0])[:10]
        for row in conn.execute(
            "SELECT date FROM trade_calendar WHERE date <= ? ORDER BY date", (end,)
        )
    ]


def _assemble_close_matrix(
    conn: sqlite3.Connection,
    codes: list[str],
    data_start: str,
    end: str,
) -> tuple[list[str], np.ndarray, np.ndarray]:
    """返回按日期升序的 (dates, ffilled close, has_bar)；形状均为 [D, C]。"""
    code_index = {code: idx for idx, code in enumerate(codes)}
    rows = conn.execute(
        "SELECT code, date, close FROM etf_daily WHERE date >= ? AND date <= ? AND close > 0 "
        "ORDER BY date, code",
        (data_start, end),
    ).fetchall()
    if not rows:
        return [], np.empty((0, len(codes)), dtype=np.float64), np.empty((0, len(codes)), dtype=bool)
    dates: list[str] = []
    date_index: dict[str, int] = {}
    close_list: list[float] = []
    row_list: list[int] = []
    code_list: list[int] = []
    for row in rows:
        code = str(row[0])
        column = code_index.get(code)
        if column is None:
            continue
        day = str(row[1])[:10]
        row_idx = date_index.get(day)
        if row_idx is None:
            row_idx = len(dates)
            date_index[day] = row_idx
            dates.append(day)
        close_list.append(float(row[2]))
        row_list.append(row_idx)
        code_list.append(column)
    day_count = len(dates)
    column_count = len(codes)
    close = np.full((day_count, column_count), np.nan, dtype=np.float64)
    has_bar = np.zeros((day_count, column_count), dtype=bool)
    values = np.asarray(close_list, dtype=np.float64)
    if len(values):
        row_indices = np.asarray(row_list, dtype=np.int64)
        col_indices = np.asarray(code_list, dtype=np.int64)
        close[row_indices, col_indices] = values
        has_bar[row_indices, col_indices] = True
    _ffill_columns(close)
    return dates, close, has_bar


def _ffill_columns(matrix: np.ndarray) -> None:
    """按列前向填充 NaN；无前值的头部保持 NaN。"""
    if matrix.size == 0:
        return
    rows = matrix.shape[0]
    positions = np.arange(rows)
    for column in range(matrix.shape[1]):
        values = matrix[:, column]
        valid = np.flatnonzero(~np.isnan(values))
        if len(valid) == 0:
            continue
        # 用 searchsorted 给每个时间点找最近一个非 NaN 位置。
        idx = np.searchsorted(valid, positions, side="right") - 1
        filled = np.where(idx >= 0, values[valid[np.maximum(idx, 0)]], np.nan)
        matrix[:, column] = filled


def _rolling_mean(matrix: np.ndarray, window: int) -> np.ndarray:
    """列方向滚动均值；窗口内必须全为有效值（等价 pandas rolling(window).mean）。

    用滑窗直接求和而不是 cumsum 相减，避免长序列累计舍入误差在“收盘恰好等于均值”
    这类边界上把比较结果翻转。
    """
    rows, cols = matrix.shape
    out = np.full((rows, cols), np.nan, dtype=np.float64)
    if rows < window or cols == 0:
        return out
    valid = ~np.isnan(matrix)
    filled = np.where(valid, matrix, 0.0)
    count_view = np.lib.stride_tricks.sliding_window_view(
        valid.astype(np.int8), window, axis=0
    )
    good = count_view.sum(axis=2, dtype=np.int32) == window
    chunk_cols = 128
    for offset in range(0, cols, chunk_cols):
        end = min(cols, offset + chunk_cols)
        view = np.lib.stride_tricks.sliding_window_view(
            filled[:, offset:end], window, axis=0
        )
        window_sum = view.sum(axis=2)
        good_chunk = good[:, offset:end]
        out[window - 1 :, offset:end] = np.where(
            good_chunk, window_sum / float(window), np.nan
        )
    return out


def _shift(matrix: np.ndarray, periods: int, fill_value: float = np.nan) -> np.ndarray:
    out = np.full_like(matrix, fill_value)
    if periods > 0 and matrix.shape[0] > periods:
        out[periods:] = matrix[:-periods]
    elif periods < 0:
        out[: periods] = matrix[-periods:]
    else:
        out[...] = matrix
    return out


def _nan_counts_and_median(
    ret1: np.ndarray, ret1_valid: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    up = ((ret1 > 0) & ret1_valid).sum(axis=1)
    down = ((ret1 < 0) & ret1_valid).sum(axis=1)
    flat = ((ret1 == 0) & ret1_valid).sum(axis=1)
    valid_n = ret1_valid.sum(axis=1)
    masked = np.where(ret1_valid, ret1, np.nan)
    finite_count = np.isfinite(masked).sum(axis=1)
    median = np.full(ret1.shape[0], np.nan, dtype=np.float64)
    has = finite_count > 0
    if np.any(has):
        median[has] = np.nanmedian(masked[has], axis=1)
    return valid_n.astype(np.int64), up.astype(np.int64), down.astype(np.int64), flat.astype(np.int64), median


def _load_hs300(
    conn: sqlite3.Connection, data_start: str
) -> tuple[list[str], np.ndarray, np.ndarray, dict[str, float]]:
    rows = conn.execute(
        "SELECT date, close FROM index_daily WHERE code = '000300' AND date >= ? AND date <= ? "
        "ORDER BY date",
        (data_start, "9999-12-31"),
    ).fetchall()
    dates: list[str] = []
    closes: list[float] = []
    for row in rows:
        day = str(row[0])[:10]
        value = row[1]
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        dates.append(day)
        closes.append(number)
    close_array = np.asarray(closes, dtype=np.float64)
    ma = np.full(len(closes), np.nan, dtype=np.float64)
    if len(closes) >= _HS_MA_WINDOW:
        sums = np.cumsum(close_array)
        ma_raw = sums[_HS_MA_WINDOW - 1 :].copy()
        if len(closes) > _HS_MA_WINDOW:
            ma_raw[1:] -= sums[: -_HS_MA_WINDOW]
        ma[_HS_MA_WINDOW - 1 :] = ma_raw / float(_HS_MA_WINDOW)
    close_map = {
        day: value for day, value in zip(dates, closes) if np.isfinite(value) and value > 0
    }
    return dates, close_array, ma, close_map


def _to_text(day: str) -> str:
    return str(day)[:10]


def rebuild_macro_numpy(
    conn: sqlite3.Connection,
    start: str = "2015-01-01",
    end: str | None = None,
) -> dict[str, Any]:
    """用 NumPy 矩阵重建 [start, end] 的宏观日度事实；返回写入行数与区间。"""
    analytics_repo.ensure_schema(conn)
    latest_row = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
    latest = str(latest_row[0])[:10] if latest_row and latest_row[0] else None
    if not latest:
        return {"rows": 0}
    start = str(start)[:10]
    end = str(end or latest)[:10]
    codes = _equity_codes(conn)
    if not codes:
        return {"rows": 0, "start": start, "end": end}

    calendar_before_start = _trading_days_until(conn, start)
    data_start = (
        "2013-01-01"
        if start <= "2015-01-01"
        else calendar_before_start[max(0, len(calendar_before_start) - _LOOKBACK_DAYS)]
        if calendar_before_start
        else "2013-01-01"
    )
    dates, close, has_bar = _assemble_close_matrix(conn, codes, data_start, end)
    if not dates:
        return {"rows": 0, "start": start, "end": end}
    ma60 = _rolling_mean(close, _MA_WINDOW)
    valid = ~np.isnan(ma60) & has_bar
    breadth_denom = valid.sum(axis=1)
    breadth_above = ((close > ma60) & valid).sum(axis=1)
    breadth = np.where(
        breadth_denom > 0,
        breadth_above / np.where(breadth_denom > 0, breadth_denom, 1),
        np.nan,
    )
    ret1 = np.full_like(close, np.nan)
    if close.shape[0] > 1:
        prev = close[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            ret1[1:] = np.where(
                (~np.isnan(prev)) & (~np.isnan(close[1:])) & (prev != 0),
                close[1:] / prev - 1.0,
                np.nan,
            )
    prev_has_bar = _shift(has_bar.astype(bool), 1, False).astype(bool)
    ret1_valid = (~np.isnan(ret1)) & valid & prev_has_bar
    ret1_n, ret1_up, ret1_down, ret1_flat, ret1_median = _nan_counts_and_median(ret1, ret1_valid)

    hs_dates, hs_close_array, hs_ma, idx_closes = _load_hs300(conn, data_start)
    hs_index = {day: idx for idx, day in enumerate(hs_dates)}
    vol_dates, vols = compute_vol20_series(idx_closes)
    vol_by_date = dict(zip(vol_dates, vols))

    calendar_dates = [
        str(row[0])[:10]
        for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
    ]
    if not calendar_dates:
        calendar_dates = sorted(set(dates) | set(hs_dates))
    theme_growth_by_date = build_theme_share_growth_series(conn, calendar_dates)

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows: list[dict[str, Any]] = []
    start_bound = start
    end_bound = end
    for row_idx, day in enumerate(dates):
        if day < start_bound or day > end_bound:
            continue
        breadth_value = breadth[row_idx]
        if not np.isfinite(breadth_value):
            continue
        hs_pos = hs_index.get(day)
        if hs_pos is None:
            continue
        hs_close = float(hs_close_array[hs_pos])
        if not np.isfinite(hs_close):
            continue
        hs_ma_val = hs_ma[hs_pos]
        hs_ma250 = None if not np.isfinite(hs_ma_val) else float(hs_ma_val)
        below = bool(hs_ma250 is not None and hs_close < hs_ma250)
        valid_n = int(ret1_n[row_idx])
        up_n = int(ret1_up[row_idx])
        down_n = int(ret1_down[row_idx])
        flat_n = int(ret1_flat[row_idx])
        median_value = ret1_median[row_idx]
        rows.append(
            {
                "signal_date": day,
                "hs300_close": round(hs_close, 4),
                "hs300_ma250": None if hs_ma250 is None else round(hs_ma250, 4),
                "hs300_below_ma250": below,
                "breadth60": round(float(breadth_value), 4),
                "breadth_threshold": BREADTH_THRESHOLD,
                "risk_condition": bool(float(breadth_value) < BREADTH_THRESHOLD and below),
                "ret1_valid": valid_n,
                "ret1_up": up_n,
                "ret1_down": down_n,
                "ret1_flat": flat_n,
                "ret1_up_ratio": round(up_n / valid_n, 6) if valid_n else None,
                "ret1_down_ratio": round(down_n / valid_n, 6) if valid_n else None,
                "ret1_flat_ratio": round(flat_n / valid_n, 6) if valid_n else None,
                "median_ret1": None if not np.isfinite(median_value) else round(float(median_value), 6),
                "up_ratio_ma10": None,
                "hs300_vol20": vol_by_date.get(day),
                "theme_share_growth20": theme_growth_by_date.get(day),
                "generated_at": now,
            }
        )
    prior_rows = conn.execute(
        "SELECT signal_date, ret1_up_ratio FROM fact_macro_daily WHERE signal_date < ? "
        "ORDER BY signal_date DESC LIMIT ?",
        (start, UP_RATIO_MA_WINDOW - 1),
    ).fetchall()
    ratio_rows = [
        (str(row[0])[:10], row[1]) for row in reversed(prior_rows)
    ] + [(row["signal_date"], row["ret1_up_ratio"]) for row in rows]
    ratio_map = build_up_ratio_ma10_map(ratio_rows)
    for row in rows:
        row["up_ratio_ma10"] = ratio_map.get(row["signal_date"])
    with conn:
        conn.execute(
            "DELETE FROM fact_macro_daily WHERE signal_date BETWEEN ? AND ? AND hs300_close IS NULL",
            (start, end),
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


def run_macro_numpy(conn: sqlite3.Connection, start: str = "2015-01-01", end: str | None = None) -> dict[str, Any]:
    """宏观事实 NumPy 任务入口（别名，供任务编排/CLI 统一调用）。"""
    return rebuild_macro_numpy(conn, start=start, end=end)


__all__ = ["rebuild_macro_numpy", "run_macro_numpy"]
