"""每日排名 NumPy 任务的输入装配：一次加载区间所需行情/份额/基准面板。

严格保持原单日链路的时点口径：
- 进攻日线窗口 = signal 前 270 个交易日（按标的自身 K 线取最后 270 根）；
- 进攻份额窗口 = 严格早于 signal（T-1），加载窗口前冗余 120 个交易日；
- 防御面板 = 自然日 260 天窗口，close 前向填充但当日必须真有 K 线；
- 沪深300 只用于防御收益对齐；不引用信号日之后数据。
"""

from __future__ import annotations

import bisect
import sqlite3
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from pentad.core.contracts import TREASURY_CODE
from pentad.finance.marketdata.kline import macd as macd_mod
from pentad.finance.marketdata.repositories import adjustments as adjust_repo
from pentad.finance.marketdata_api import is_equity_etf, load_etf_meta
from pentad.finance.rankings.market_split_data import (
    align_market_split_factors,
    load_market_split_series,
)
from pentad.finance.rankings.numpy_tasks.models import (
    AttackInputs,
    CodeBars,
    CodeShares,
    DefenseInputs,
)
from pentad.finance.rankings.scoring import features
from pentad.finance.rankings.scoring.descriptors import slices
from pentad.finance.rankings.split_risk_data import load_split_risk_series


def _date_key(day: str) -> int:
    return int(str(day)[:10].replace("-", ""))


def _signal_days(calendar: list[str], start: str, end: str) -> list[str]:
    return [day for day in calendar if start <= day <= end]


def _meta(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    return {str(row["code"]): row for row in load_etf_meta(conn)}


def _calendar(conn: sqlite3.Connection) -> list[str]:
    return [
        str(row[0])[:10]
        for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
    ]


def _global_meta_counts(
    conn: sqlite3.Connection, signal_days: list[str]
) -> tuple[dict[str, int], dict[str, str]]:
    """universe = 当日全市场 etf_daily 行数；data_through = <= signal 的最新行情日。"""
    if not signal_days:
        return {}, {}
    start, end = signal_days[0], signal_days[-1]
    universe = {
        str(row[0])[:10]: int(row[1])
        for row in conn.execute(
            "SELECT date, COUNT(*) FROM etf_daily WHERE date BETWEEN ? AND ? GROUP BY date",
            (start, end),
        )
    }
    all_daily_dates = [
        str(row[0])[:10]
        for row in conn.execute("SELECT DISTINCT date FROM etf_daily WHERE date <= ? ORDER BY date", (end,))
    ]
    data_through: dict[str, str] = {}
    for day in signal_days:
        pos = bisect.bisect_right(all_daily_dates, day) - 1
        if pos >= 0:
            data_through[day] = all_daily_dates[pos]
    return universe, data_through


def _ffill_columns(matrix: np.ndarray) -> None:
    if matrix.size == 0:
        return
    rows = matrix.shape[0]
    positions = np.arange(rows)
    for column in range(matrix.shape[1]):
        values = matrix[:, column]
        valid = np.flatnonzero(~np.isnan(values))
        if len(valid) == 0:
            continue
        idx = np.searchsorted(valid, positions, side="right") - 1
        matrix[:, column] = np.where(
            idx >= 0, values[valid[np.maximum(idx, 0)]], np.nan
        )


def _rolling_mean(matrix: np.ndarray, window: int) -> np.ndarray:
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
    chunk_cols = 64
    for offset in range(0, cols, chunk_cols):
        end = min(cols, offset + chunk_cols)
        view = np.lib.stride_tricks.sliding_window_view(
            filled[:, offset:end], window, axis=0
        )
        window_sum = view.sum(axis=2)
        out[window - 1 :, offset:end] = np.where(
            good[:, offset:end], window_sum / float(window), np.nan
        )
    return out


def _macd_zero_cross_age(close: np.ndarray) -> np.ndarray:
    """按现有日线 MACD 递推口径计算每个 bar 的 zero_cross_age（无效为 NaN）。"""
    length = len(close)
    out = np.full(length, np.nan, dtype=np.float64)
    if length == 0:
        return out
    filled = close.copy()
    last: float | None = None
    for index in range(length):
        value = filled[index]
        if not np.isnan(value):
            last = float(value)
        filled[index] = np.nan if last is None else last
    finite = np.flatnonzero(~np.isnan(filled))
    if len(finite) == 0:
        return out
    start = int(finite[0])
    values = filled[start:]
    # 与 macd.ema 完全相同的递推（先快后慢再信号）。
    fast = np.empty(len(values), dtype=np.float64)
    slow = np.empty(len(values), dtype=np.float64)
    alpha_fast = 2.0 / (macd_mod.FAST + 1)
    alpha_slow = 2.0 / (macd_mod.SLOW + 1)
    for i, value in enumerate(values):
        fast[i] = value if i == 0 else alpha_fast * value + (1.0 - alpha_fast) * fast[i - 1]
        slow[i] = value if i == 0 else alpha_slow * value + (1.0 - alpha_slow) * slow[i - 1]
    dif = fast - slow
    alpha_signal = 2.0 / (macd_mod.SIGNAL + 1)
    dea = np.empty(len(values), dtype=np.float64)
    for i, value in enumerate(dif):
        dea[i] = value if i == 0 else alpha_signal * value + (1.0 - alpha_signal) * dea[i - 1]
    dif_arr = np.full(length, np.nan, dtype=np.float64)
    dea_arr = np.full(length, np.nan, dtype=np.float64)
    for offset in range(len(values)):
        index = start + offset
        if offset >= macd_mod.SLOW - 1:
            dif_arr[index] = dif[offset]
        if offset >= macd_mod.MIN_BARS:
            dea_arr[index] = dea[offset]
    finite_win = np.isfinite(dif_arr) & np.isfinite(dea_arr)
    rolling_finite = np.zeros(length, dtype=np.int32)
    if length >= 60:
        count_view = np.lib.stride_tricks.sliding_window_view(
            finite_win.astype(np.int8), 60
        )
        rolling_finite[59:] = count_view.sum(axis=1, dtype=np.int32)
    signed = dif_arr - dea_arr
    transition = np.zeros(length, dtype=bool)
    if length > 1:
        both = np.isfinite(signed[:-1]) & np.isfinite(signed[1:])
        transition[1:] = both & ((signed[1:] > 0) != (signed[:-1] > 0))
    last_transition = np.maximum.accumulate(np.where(transition, np.arange(length), -1))
    positions = np.arange(length)
    eligible = (positions >= 60) & (rolling_finite == 60)
    lower = positions - 59
    has_transition = last_transition >= lower + 1
    age = np.where(has_transition, positions - last_transition, 60).astype(np.float64)
    out[eligible] = age[eligible]
    return out


def _load_bars_for_codes(
    conn: sqlite3.Connection,
    codes: set[str],
    start: str,
    end: str,
    calendar_index: dict[str, int],
) -> dict[str, CodeBars]:
    raw: dict[str, dict[str, list[float]]] = {}
    for row in conn.execute(
        "SELECT code, date, close, volume, raw_close FROM etf_daily "
        "WHERE date BETWEEN ? AND ? ORDER BY code, date",
        (start, end),
    ):
        code = str(row[0])
        if code not in codes:
            continue
        day = str(row[1])[:10]
        bucket = raw.setdefault(
            code, {"keys": [], "cal": [], "close": [], "volume": [], "raw_close": []}
        )
        bucket["keys"].append(_date_key(day))
        bucket["cal"].append(calendar_index.get(day, -1))
        bucket["close"].append(np.nan if row[2] is None else float(row[2]))
        bucket["volume"].append(np.nan if row[3] is None else float(row[3]))
        bucket["raw_close"].append(np.nan if row[4] is None else float(row[4]))
    result: dict[str, CodeBars] = {}
    for code, bucket in raw.items():
        close = np.asarray(bucket["close"], dtype=np.float64)
        result[code] = CodeBars(
            calendar_index=np.asarray(bucket["cal"], dtype=np.int64),
            date_keys=np.asarray(bucket["keys"], dtype=np.int64),
            close=close,
            volume=np.asarray(bucket["volume"], dtype=np.float64),
            raw_close=np.asarray(bucket["raw_close"], dtype=np.float64),
            zero_cross_age=_macd_zero_cross_age(close),
        )
    return result


def _load_attack_shares(
    conn: sqlite3.Connection,
    attack_codes: set[str],
    shares_start: str,
    end: str,
) -> dict[str, CodeShares]:
    events: dict[str, tuple[list[tuple[int, float]], set[int]]] = {}
    for row in conn.execute(
        "SELECT code, date, ratio, method FROM etf_share_scale WHERE date <= ? ORDER BY code, date, method",
        (end,),
    ):
        code = str(row[0])
        day_key = _date_key(row[1])
        splits, event_dates = events.setdefault(code, ([], set()))
        event_dates.add(day_key)
        if str(row[3]) == "split" and row[2] is not None:
            splits.append((day_key, float(row[2])))
    raw_map: dict[str, dict[str, list[Any]]] = {}
    for row in conn.execute(
        "SELECT code, date, shares_yi FROM etf_shares WHERE date BETWEEN ? AND ? ORDER BY code, date",
        (shares_start, end),
    ):
        code = str(row[0])
        if code not in attack_codes:
            continue
        bucket = raw_map.setdefault(code, {"keys": [], "raw": []})
        bucket["keys"].append(_date_key(row[1]))
        value = row[2]
        bucket["raw"].append(np.nan if value is None else float(value))
    result: dict[str, CodeShares] = {}
    for code, bucket in raw_map.items():
        keys = np.asarray(bucket["keys"], dtype=np.int64)
        raw = np.asarray(bucket["raw"], dtype=np.float64)
        normalized = raw.copy()
        splits, event_dates = events.get(code, ([], set()))
        for split_key, ratio in sorted(splits):
            normalized[keys < split_key] *= ratio
        marker = np.array([int(key) in event_dates for key in keys], dtype=bool)
        result[code] = CodeShares(
            date_keys=keys, raw=raw, normalized=normalized, event=marker
        )
    return result


def load_attack_inputs(
    conn: sqlite3.Connection, start: str, end: str
) -> AttackInputs:
    calendar = _calendar(conn)
    signal_days = _signal_days(calendar, start, end)
    meta = _meta(conn)
    codes = tuple(
        sorted(
            code
            for code, info in meta.items()
            if is_equity_etf(info.get("fund_type"), info.get("category"), info.get("name"))
        )
    )
    if not signal_days:
        return AttackInputs(
            calendar=tuple(calendar),
            signal_days=(),
            meta=meta,
            codes=codes,
            bars={},
            shares={},
            shares_through={},
            universe={},
            data_through={},
            qfq_revision=adjust_repo.qfq_revision(conn),
            split_risk=load_split_risk_series(conn, start, end),
            market_split={},
        )
    calendar_index = {day: idx for idx, day in enumerate(calendar)}
    start_idx = calendar_index[signal_days[0]]
    daily_start_idx = max(0, start_idx - features.HISTORY_DAYS)
    shares_start_idx = max(0, start_idx - slices.SHARES_SLICE_DAYS * 2)
    data_start = calendar[daily_start_idx]
    shares_start = calendar[shares_start_idx]
    universe, data_through = _global_meta_counts(conn, signal_days)
    shares_dates = [
        str(row[0])[:10]
        for row in conn.execute("SELECT DISTINCT date FROM etf_shares WHERE date <= ? ORDER BY date", (end,))
    ]
    shares_through: dict[str, str | None] = {}
    for day in signal_days:
        pos = bisect.bisect_left(shares_dates, day) - 1
        shares_through[day] = shares_dates[pos] if pos >= 0 else None
    bars = _load_bars_for_codes(conn, set(codes), data_start, end, calendar_index)
    shares = _load_attack_shares(conn, set(codes), shares_start, end)
    split_risk = load_split_risk_series(conn, start, end)
    market_split_factors = load_market_split_series(conn, end)
    market_split = align_market_split_factors(market_split_factors, signal_days)
    return AttackInputs(
        calendar=tuple(calendar),
        signal_days=tuple(signal_days),
        meta=meta,
        codes=codes,
        bars=bars,
        shares=shares,
        shares_through=shares_through,
        universe=universe,
        data_through=data_through,
        qfq_revision=adjust_repo.qfq_revision(conn),
        split_risk=split_risk,
        market_split=market_split,
    )


def _index_000300_map(conn: sqlite3.Connection) -> tuple[dict[str, float], dict[str, str]]:
    closes: dict[str, float] = {}
    prev_date: dict[str, str] = {}
    last_day: str | None = None
    for row in conn.execute(
        "SELECT date, close FROM index_daily WHERE code='000300' ORDER BY date"
    ):
        day = str(row[0])[:10]
        if row[1] is None:
            continue
        value = float(row[1])
        closes[day] = value
        if last_day is not None:
            prev_date[day] = last_day
        last_day = day
    return closes, prev_date


def load_defense_inputs(
    conn: sqlite3.Connection, start: str, end: str
) -> DefenseInputs:
    calendar = _calendar(conn)
    signal_days = _signal_days(calendar, start, end)
    meta = _meta(conn)
    codes = tuple(
        sorted(
            code
            for code, info in meta.items()
            if is_equity_etf(info.get("fund_type"), info.get("category"), info.get("name"))
        )
    )
    code_names = {code: info.get("name") for code, info in meta.items()}
    if not signal_days:
        return DefenseInputs(
            calendar=tuple(calendar),
            signal_days=(),
            meta=meta,
            code_names=code_names,
            codes=codes,
            panel_dates=(),
            panel_close=np.empty((0, 0), dtype=np.float64),
            panel_amount_raw=np.empty((0, 0), dtype=np.float64),
            panel_amount_close=np.empty((0, 0), dtype=np.float64),
            panel_missing_cum=np.empty((1, 0), dtype=np.int32),
            panel_window_start=np.empty(0, dtype=np.int32),
            panel_returns=np.empty((0, 0), dtype=np.float64),
            panel_ma60=np.empty((0, 0), dtype=np.float64),
            panel_has_raw=np.empty((0, 0), dtype=bool),
            market_returns=np.empty(0, dtype=np.float64),
            market_has=np.empty(0, dtype=bool),
            universe={},
            data_through={},
            qfq_revision=adjust_repo.qfq_revision(conn),
        )
    universe, data_through = _global_meta_counts(conn, signal_days)
    earliest = datetime.strptime(signal_days[0], "%Y-%m-%d") - timedelta(days=260)
    panel_start = earliest.strftime("%Y-%m-%d")
    end_day = signal_days[-1]
    include_codes = set(codes) | {TREASURY_CODE}
    include_order = list(codes)
    include_index = {code: idx for idx, code in enumerate(include_order)}
    # 防御面板需要额外保留 TREASURY_CODE 列（不在 codes 候选池中，但参与 raw/close 面板）。
    if TREASURY_CODE not in include_index:
        include_order.append(TREASURY_CODE)
        include_index[TREASURY_CODE] = len(include_order) - 1
    column_count = len(include_order)

    rows = []
    date_index: dict[str, int] = {}
    dates: list[str] = []
    for row in conn.execute(
        "SELECT code, date, close, raw_close, volume FROM etf_daily "
        "WHERE date BETWEEN ? AND ? AND close > 0 AND volume IS NOT NULL ORDER BY date, code",
        (panel_start, end_day),
    ):
        code = str(row[0])
        if code not in include_codes:
            continue
        day = str(row[1])[:10]
        row_idx = date_index.get(day)
        if row_idx is None:
            row_idx = len(dates)
            date_index[day] = row_idx
            dates.append(day)
        rows.append(
            (
                row_idx,
                include_index[code],
                float(row[2]),
                np.nan if row[3] is None else float(row[3]),
                float(row[4]),
                code,
            )
        )
    day_count = len(dates)
    close_raw = np.full((day_count, column_count), np.nan, dtype=np.float64)
    raw_close_raw = np.full((day_count, column_count), np.nan, dtype=np.float64)
    volume_raw = np.full((day_count, column_count), np.nan, dtype=np.float64)
    has_raw = np.zeros((day_count, column_count), dtype=bool)
    missing_raw = np.zeros(column_count, dtype=bool)
    for row_idx, col_idx, close_val, raw_val, volume_val, _code in rows:
        close_raw[row_idx, col_idx] = close_val
        raw_close_raw[row_idx, col_idx] = raw_val
        volume_raw[row_idx, col_idx] = volume_val
        has_raw[row_idx, col_idx] = True
        if np.isnan(raw_val):
            missing_raw[col_idx] = True

    close = close_raw.copy()
    _ffill_columns(close)
    # 成交额口径：单个信号日的窗口内只要有 raw_close 缺失，该标的整段回退 close；
    # 共享面板保留 raw/close 两套口径 + 窗口缺失前缀和，由每日计算按窗口决定。
    amount_price_raw = raw_close_raw.copy()
    _ffill_columns(amount_price_raw)
    volume = volume_raw.copy()
    _ffill_columns(volume)
    amount_raw = volume * amount_price_raw * 100.0
    amount_close = volume * close * 100.0
    candidate_cols = [include_index[c] for c in codes]
    missing_flag = has_raw[:, candidate_cols] & np.isnan(raw_close_raw[:, candidate_cols])
    missing_cum = np.vstack(
        [
            np.zeros((1, len(candidate_cols)), dtype=np.int32),
            np.cumsum(missing_flag, axis=0, dtype=np.int32),
        ]
    )
    window_start = np.empty(day_count, dtype=np.int32)
    for idx, day in enumerate(dates):
        threshold = (
            datetime.strptime(day, "%Y-%m-%d") - timedelta(days=260)
        ).strftime("%Y-%m-%d")
        window_start[idx] = bisect.bisect_left(dates, threshold)

    returns = np.full_like(close, np.nan)
    if day_count > 1:
        prev = close[:-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            returns[1:] = np.where(
                np.isfinite(prev) & np.isfinite(close[1:]) & (prev != 0),
                close[1:] / prev - 1.0,
                np.nan,
            )
    ma60 = _rolling_mean(close, 60)

    hs_closes, hs_prev = _index_000300_map(conn)
    market_returns = np.full(day_count, np.nan, dtype=np.float64)
    for idx, day in enumerate(dates):
        if day in hs_closes and day in hs_prev:
            prev_close = hs_closes.get(hs_prev[day])
            cur_close = hs_closes[day]
            if prev_close and cur_close is not None and prev_close != 0:
                market_returns[idx] = cur_close / prev_close - 1.0
    market_has = np.isfinite(market_returns)

    # 只保留候选池列给 attack 侧使用，treasury 列不参与候选和相关性选择。
    return DefenseInputs(
        calendar=tuple(calendar),
        signal_days=tuple(signal_days),
        meta=meta,
        code_names=code_names,
        codes=codes,
        panel_dates=tuple(dates),
        panel_close=close[:, candidate_cols],
        panel_amount_raw=amount_raw[:, candidate_cols],
        panel_amount_close=amount_close[:, candidate_cols],
        panel_missing_cum=missing_cum,
        panel_window_start=window_start,
        panel_returns=returns[:, candidate_cols],
        panel_ma60=ma60[:, candidate_cols],
        panel_has_raw=has_raw[:, candidate_cols],
        market_returns=market_returns,
        market_has=market_has,
        universe=universe,
        data_through=data_through,
        qfq_revision=adjust_repo.qfq_revision(conn),
    )
