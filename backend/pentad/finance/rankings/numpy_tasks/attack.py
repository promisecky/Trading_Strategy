"""进攻每日排名 NumPy 计算：截面因子矩阵化 + 候选池/秩变换/排序。

输入来自 `AttackInputs`（行情/份额/行业拆分风险一次加载）；与 `build_attack_day`
保持同一规则：
- 6 因子秩变换与固定权重、高位高波惩罚；
- 行业拆分风险：命中行业固定扣分并保留行业内部排序；
- 全市场20日拆分ETF事实：读取 fact_macro_split_daily T-1 最近行，全市场同值市场级扣分并写入明细；
- 候选池先 AUM 门槛，再按当日正成交额中位数（较低一侧）截断；
- 因子值/排名/明细字段与旧实现一致。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pentad.core.config import RAW_PRICE_FALLBACK
from pentad.finance.rankings.constants import ATTACK_RULE_VERSION
from pentad.finance.rankings.market_split_factor import MarketSplitFactor
from pentad.finance.rankings.numpy_tasks.inputs import _date_key
from pentad.finance.rankings.numpy_tasks.models import AttackInputs, CodeBars, RankingDayOutput
from pentad.finance.rankings.scoring.core import score as core_score
from pentad.finance.rankings.scoring.features import DEFAULT_MIN_AUM_YI
from pentad.finance.rankings.split_risk import (
    ActiveBoardRisk,
    ActiveSplitIndustry,
    day_split_risk_payload,
    penalty_factor_row,
    split_status_payload,
)

_PAD_ROWS = 270
_WINDOW_270 = 270
_COL_CHUNK = 64
_MIN_RANK_SAMPLE = core_score.MIN_RANK_SAMPLE
_CORE_WEIGHTS = core_score.CORE_WEIGHTS
_CORE_FEATURES = core_score.CORE_FEATURES
_HIGH_VOL_MIN = core_score.HIGH_VOL_MIN
_HIGH_POS_DRAWDOWN = core_score.HIGH_POS_DRAWDOWN
_HIGH_VOL_PENALTY = core_score.HIGH_VOL_PENALTY
_HIGH_POS_WINDOW = core_score.HIGH_POS_WINDOW
_MACD_BARS = core_score.MACD_BARS
_FACTOR_LABELS = core_score.FACTOR_LABELS
_FACTOR_KINDS = core_score.FACTOR_KINDS


def _window_view(grid: np.ndarray, width: int, row_positions: np.ndarray) -> np.ndarray:
    view = np.lib.stride_tricks.sliding_window_view(grid, width, axis=0)
    return view[row_positions - width + 1]


def _safe_ratio(numerator: np.ndarray, base: np.ndarray) -> np.ndarray:
    valid = np.isfinite(base) & (base > 0) & np.isfinite(numerator)
    return np.where(valid, numerator / np.where(valid, base, 1.0) - 1.0, np.nan)


def _average_ranks(values: np.ndarray) -> np.ndarray:
    count = len(values)
    if count == 0:
        return np.empty(0, dtype=np.float64)
    order = np.argsort(values, kind="mergesort")
    sorted_values = values[order]
    starts = np.concatenate(([0], np.flatnonzero(sorted_values[1:] != sorted_values[:-1]) + 1))
    ends = np.concatenate((starts[1:] - 1, [count - 1]))
    averages = (starts + ends) / 2.0 + 1.0
    grouped = np.repeat(averages, ends - starts + 1)
    out = np.empty(count, dtype=np.float64)
    out[order] = grouped
    return out


def rank_z(values: np.ndarray) -> np.ndarray:
    """截面百分位秩映射到 [-1,1]；并列取平均，缺失给 0，样本不足全 0。"""
    out = np.zeros(len(values), dtype=np.float64)
    finite_mask = np.isfinite(values)
    indices = np.flatnonzero(finite_mask)
    n = len(indices)
    if n < _MIN_RANK_SAMPLE:
        return out
    ranks = _average_ranks(values[indices])
    out[indices] = (ranks / (n + 1.0) - 0.5) * 2.0
    return out


def _factor_rows(
    values: dict[str, float],
    z_values: dict[str, float],
    vol20: float,
    dd250: float,
    split: ActiveSplitIndustry | ActiveBoardRisk | None = None,
    split_exposure: float | None = None,
    market_split: MarketSplitFactor | None = None,
    bear_cleared: ActiveSplitIndustry | ActiveBoardRisk | None = None,
    bear_exposure: float | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in _CORE_FEATURES:
        raw_value = values.get(name, math.nan)
        finite = math.isfinite(raw_value)
        rank = z_values.get(name, 0.0)
        weight = _CORE_WEIGHTS[name]
        out.append(
            {
                "key": name,
                "label": _FACTOR_LABELS[name],
                "kind": _FACTOR_KINDS[name],
                "value": float(raw_value) if finite else None,
                "z": round(float(rank), 6),
                "weight": weight,
                "contrib": round(weight * float(rank), 6),
            }
        )
    if math.isfinite(vol20) and math.isfinite(dd250) and vol20 >= _HIGH_VOL_MIN and dd250 >= _HIGH_POS_DRAWDOWN:
        out.append(
            {
                "key": "high_vol_penalty",
                "label": "高位高波惩罚",
                "kind": "pct",
                "value": float(dd250),
                "z": None,
                "weight": None,
                "contrib": round(-_HIGH_VOL_PENALTY, 6),
            }
        )
    split_row = penalty_factor_row(split, split_exposure)
    if split_row is not None:
        out.append(split_row)
    if bear_cleared is not None:
        note = bear_cleared.note
        if bear_exposure is not None:
            note = f"{note}；本 ETF 该行业暴露 {bear_exposure:.0%}"
        out.append(
            {
                "key": "split_bear_cleared",
                "label": "拆分降权（熊市清空）",
                "kind": "num",
                "value": None,
                "z": None,
                "weight": None,
                "contrib": 0.0,
                "note": (
                    "信号日 risk_condition=1 按规则清空拆分风险；"
                    f"原本命中：{note}；当日不扣分"
                ),
            }
        )
    if market_split is not None:
        out.append(market_split.factor_row())
    return out


def _is_gap_code(bars: CodeBars) -> bool:
    if len(bars.calendar_index) <= 1:
        return False
    diffs = np.diff(bars.calendar_index)
    return bool(np.any(diffs > 1))


def _build_dense_grid(
    inputs: AttackInputs, days: list[str]
) -> tuple[
    list[str],
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    list[int],
]:
    """构建 chunk 对应的局部日历网格（含顶部 270 行 NaN 填充）。"""
    calendar = list(inputs.calendar)
    day_positions = [calendar.index(day) for day in days]
    first_pos, last_pos = day_positions[0], day_positions[-1]
    grid_start = max(0, first_pos - _WINDOW_270)
    grid_calendar = calendar[grid_start : last_pos + 1]
    grid_len = len(grid_calendar)
    total_rows = _PAD_ROWS + grid_len
    columns = len(inputs.codes)
    code_index = {code: idx for idx, code in enumerate(inputs.codes)}
    close = np.full((total_rows, columns), np.nan, dtype=np.float64)
    raw_close = np.full((total_rows, columns), np.nan, dtype=np.float64)
    volume = np.full((total_rows, columns), np.nan, dtype=np.float64)
    zero_age = np.full((total_rows, columns), np.nan, dtype=np.float64)
    filled_gap = np.zeros(columns, dtype=bool)
    for code in inputs.codes:
        bars = inputs.bars.get(code)
        if bars is None:
            continue
        column = code_index[code]
        cal = bars.calendar_index
        mask = (cal >= grid_start) & (cal <= last_pos)
        if not np.any(mask):
            continue
        rows = _PAD_ROWS + (cal[mask] - grid_start)
        close[rows, column] = bars.close[mask]
        raw_close[rows, column] = bars.raw_close[mask]
        volume[rows, column] = bars.volume[mask]
        zero_age[rows, column] = bars.zero_cross_age[mask]
        filled_gap[column] = _is_gap_code(bars)
    row_positions = _PAD_ROWS + np.asarray(
        [pos - grid_start for pos in day_positions], dtype=np.int64
    )
    return (
        grid_calendar,
        close,
        raw_close,
        volume,
        zero_age,
        filled_gap,
        row_positions,
        np.asarray(day_positions, dtype=np.int64),
        np.asarray([pos - grid_start for pos in day_positions], dtype=np.int64),
        [grid_start, last_pos],
    )


def _dense_bar_features(
    close_grid: np.ndarray,
    raw_grid: np.ndarray,
    volume_grid: np.ndarray,
    zero_grid: np.ndarray,
    row_positions: np.ndarray,
    columns_count: int,
) -> dict[str, np.ndarray]:
    rows_count = len(row_positions)
    features = {
        name: np.full((rows_count, columns_count), np.nan, dtype=np.float64)
        for name in (
            "dd60",
            "z20",
            "r250",
            "flow_z_60",
            "amount_z_60",
            "zero_cross_age",
            "vol20",
            "dd250",
            "amount_yi",
            "aum_yi",
        )
    }
    valid_basic = np.zeros((rows_count, columns_count), dtype=bool)
    # 计数（当日及之前真实 K 线数）与成交额
    close_count_cum = np.cumsum(np.isfinite(close_grid), axis=0)
    features["zero_cross_age"][:, :] = zero_grid[row_positions, :]
    sqrt252 = math.sqrt(252.0)
    sqrt20 = math.sqrt(20.0)

    for col_start in range(0, columns_count, _COL_CHUNK):
        col_end = min(columns_count, col_start + _COL_CHUNK)
        cols = slice(col_start, col_end)
        close = close_grid[:, cols]
        raw = raw_grid[:, cols]
        volume = volume_grid[:, cols]
        values: dict[str, np.ndarray] = {}

        # 基础行条件：len(bars)>=62、最后 61 根 close>0、最后 20 根 volume>0。
        bar_count = close_count_cum[row_positions, cols]
        w_close61 = _window_view(close, 61, row_positions)
        w_vol20 = _window_view(volume, 20, row_positions)
        close_ok = np.all(np.isfinite(w_close61) & (w_close61 > 0), axis=2)
        vol_ok = np.all(np.isfinite(w_vol20) & (w_vol20 > 0), axis=2)
        valid_basic[:, cols] = (bar_count >= 62) & close_ok & vol_ok

        w_close60 = _window_view(close, 60, row_positions)
        close60_valid = np.isfinite(w_close60) & (w_close60 > 0)
        # r5/r20/r250：连续标的用行位移等价于标的自身最后 N 根 bar。
        last_close = close[row_positions]
        for name, shift in (("r5", 5), ("r20", 20), ("r250", 250)):
            base = close[row_positions - shift]
            values[name] = _safe_ratio(last_close, base)
        dd60_peak = np.where(np.isfinite(w_close60), w_close60, -np.inf).max(axis=2)
        dd60_peak = np.where(np.isfinite(dd60_peak) & (dd60_peak > 0), dd60_peak, np.nan)
        values["dd60"] = last_close / dd60_peak - 1.0

        # vol20：最后 20 个收益的总体标准差 * sqrt(252)。
        w_close21 = _window_view(close, 21, row_positions)
        prev_c = w_close21[:, :, :-1]
        cur_c = w_close21[:, :, 1:]
        with np.errstate(divide="ignore", invalid="ignore"):
            rets = np.where(
                np.isfinite(prev_c) & np.isfinite(cur_c) & (prev_c > 0),
                cur_c / prev_c - 1.0,
                np.nan,
            )
        ret_mean = np.mean(rets, axis=2)
        ret_diff = rets - ret_mean[:, :, None]
        vol20 = np.sqrt(np.mean(ret_diff * ret_diff, axis=2)) * sqrt252
        values["vol20"] = vol20
        values["z20"] = np.where(
            (bar_count >= 61) & np.isfinite(values["r20"]) & np.isfinite(vol20) & (vol20 != 0),
            values["r20"] / (vol20 / sqrt252 * sqrt20),
            np.nan,
        )

        # dd250
        w_close250 = _window_view(close, 250, row_positions)
        peak250 = np.where(np.isfinite(w_close250), w_close250, -np.inf).max(axis=2)
        peak250 = np.where(np.isfinite(peak250) & (peak250 > 0), peak250, np.nan)
        values["dd250"] = np.where(
            bar_count >= _HIGH_POS_WINDOW, last_close / peak250 - 1.0, np.nan
        )

        # amount_z_60（最后 60 根；raw 全有则 raw，否则按开关回退 qfq）
        w_raw60 = _window_view(raw, 60, row_positions)
        w_vol60 = _window_view(volume, 60, row_positions)
        raw_ok60 = np.all(np.isfinite(w_raw60) & (w_raw60 > 0), axis=2)
        close_ok60 = np.all(close60_valid, axis=2)
        basis_ok60 = raw_ok60 | (RAW_PRICE_FALLBACK & close_ok60)
        price60 = np.where(raw_ok60[:, :, None], w_raw60, w_close60)
        amounts60 = np.where(basis_ok60[:, :, None], w_vol60 * price60, np.nan)
        all_finite60 = np.all(np.isfinite(amounts60), axis=2)
        mean60 = np.mean(amounts60, axis=2)
        last5_mean = np.mean(amounts60[:, :, -5:], axis=2)
        sd60 = np.sqrt(np.mean((amounts60 - mean60[:, :, None]) ** 2, axis=2))
        values["amount_z_60"] = np.where(
            all_finite60 & np.isfinite(sd60) & (sd60 > 0),
            (last5_mean - mean60) / sd60,
            np.nan,
        )

        # amount_yi（profile.build 最后 20 根口径，含 100 股/手与亿元换算）
        w_raw20 = _window_view(raw, 20, row_positions)
        w_close20 = _window_view(close, 20, row_positions)
        raw_ok20 = np.all(np.isfinite(w_raw20) & (w_raw20 > 0), axis=2)
        close_ok20 = np.all(np.isfinite(w_close20) & (w_close20 > 0), axis=2)
        basis_ok20 = raw_ok20 | (RAW_PRICE_FALLBACK & close_ok20)
        price20 = np.where(raw_ok20[:, :, None], w_raw20, w_close20)
        amounts20 = np.where(basis_ok20[:, :, None], w_vol20 * price20 * 100.0 / 1e8, np.nan)
        max_amount20 = np.where(np.isfinite(amounts20), amounts20, -np.inf).max(axis=2)
        amount_ok = basis_ok20 & np.all(np.isfinite(amounts20), axis=2) & (max_amount20 <= 1000.0)
        values["amount_yi"] = np.where(amount_ok, amounts20[:, :, -1], np.nan)
        features["amount_yi"][:, cols] = values["amount_yi"]

        # 写入特征列块
        for name in ("dd60", "z20", "r250", "vol20", "dd250", "amount_z_60"):
            features[name][:, cols] = values[name]
        # 更新 valid_basic 写入
        valid_basic[:, cols] = (bar_count >= 62) & close_ok & vol_ok
    return {"features": features, "valid_basic": valid_basic}


def _exact_gap_features(
    bars: CodeBars, signal_keys: np.ndarray
) -> dict[str, np.ndarray]:
    """按标的自身 K 线精确计算窗口特征（处理停牌/缺口标的）。"""
    rows_count = len(signal_keys)
    out = {
        name: np.full(rows_count, np.nan, dtype=np.float64)
        for name in (
            "dd60",
            "z20",
            "r250",
            "amount_z_60",
            "vol20",
            "dd250",
            "amount_yi",
            "basic",
        )
    }
    keys = bars.date_keys
    positions = np.searchsorted(keys, signal_keys)
    match = (positions < len(keys)) & (
        keys[np.minimum(positions, len(keys) - 1)] == signal_keys
    )
    if not np.any(match):
        return out
    row_idx = np.flatnonzero(match)
    p = positions[match]
    close = bars.close
    volume = bars.volume
    raw = bars.raw_close
    pad_len = _PAD_ROWS
    close_pad = np.concatenate([np.full(pad_len, np.nan), close])
    volume_pad = np.concatenate([np.full(pad_len, np.nan), volume])
    raw_pad = np.concatenate([np.full(pad_len, np.nan), raw])
    row_positions = p + pad_len
    count = np.minimum(p + 1, _WINDOW_270)
    w_close61 = _window_view(close_pad, 61, row_positions)
    w_vol20 = _window_view(volume_pad, 20, row_positions)
    close_ok = np.all(np.isfinite(w_close61) & (w_close61 > 0), axis=1)
    vol_ok = np.all(np.isfinite(w_vol20) & (w_vol20 > 0), axis=1)
    basic = (count >= 62) & close_ok & vol_ok
    out["basic"][row_idx] = basic.astype(float)

    last_close = close_pad[row_positions]
    for name, shift in (("r5", 5), ("r20", 20), ("r250", 250)):
        base = close_pad[row_positions - shift]
        out[name] = out.get(name, np.full(rows_count, np.nan, dtype=np.float64))
        out[name][row_idx] = np.where(
            np.isfinite(base) & (base > 0) & np.isfinite(last_close),
            last_close / np.where(base > 0, base, 1.0) - 1.0,
            np.nan,
        )
    w_close60 = _window_view(close_pad, 60, row_positions)
    peak60 = np.where(np.isfinite(w_close60), w_close60, -np.inf).max(axis=1)
    peak60 = np.where(np.isfinite(peak60) & (peak60 > 0), peak60, np.nan)
    out["dd60"][row_idx] = last_close / peak60 - 1.0
    w_close21 = _window_view(close_pad, 21, row_positions)
    prev_c = w_close21[:, :-1]
    cur_c = w_close21[:, 1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        rets = np.where(
            np.isfinite(prev_c) & np.isfinite(cur_c) & (prev_c > 0),
            cur_c / prev_c - 1.0,
            np.nan,
        )
    mean_ret = np.mean(rets, axis=1)
    vol20 = np.sqrt(np.mean((rets - mean_ret[:, None]) ** 2, axis=1)) * math.sqrt(252.0)
    out["vol20"][row_idx] = vol20
    r20_vals = out["r20"][row_idx] if "r20" in out else np.full(len(row_idx), np.nan)
    out["z20"][row_idx] = np.where(
        (count >= 61) & np.isfinite(r20_vals) & np.isfinite(vol20) & (vol20 != 0),
        r20_vals / (vol20 / math.sqrt(252.0) * math.sqrt(20.0)),
        np.nan,
    )
    w_close250 = _window_view(close_pad, 250, row_positions)
    peak250 = np.where(np.isfinite(w_close250), w_close250, -np.inf).max(axis=1)
    peak250 = np.where(np.isfinite(peak250) & (peak250 > 0), peak250, np.nan)
    out["dd250"][row_idx] = np.where(count >= _HIGH_POS_WINDOW, last_close / peak250 - 1.0, np.nan)

    w_raw60 = _window_view(raw_pad, 60, row_positions)
    w_vol60 = _window_view(volume_pad, 60, row_positions)
    raw_ok60 = np.all(np.isfinite(w_raw60) & (w_raw60 > 0), axis=1)
    close_ok60 = np.all(np.isfinite(w_close60) & (w_close60 > 0), axis=1)
    basis_ok60 = raw_ok60 | (RAW_PRICE_FALLBACK & close_ok60)
    price60 = np.where(raw_ok60[:, None], w_raw60, w_close60)
    amounts60 = np.where(basis_ok60[:, None], w_vol60 * price60, np.nan)
    all_finite60 = np.all(np.isfinite(amounts60), axis=1)
    mean60 = np.mean(amounts60, axis=1)
    last5_mean = np.mean(amounts60[:, -5:], axis=1)
    sd60 = np.sqrt(np.mean((amounts60 - mean60[:, None]) ** 2, axis=1))
    out["amount_z_60"][row_idx] = np.where(
        all_finite60 & np.isfinite(sd60) & (sd60 > 0),
        (last5_mean - mean60) / np.where(sd60 > 0, sd60, 1.0),
        np.nan,
    )
    w_raw20 = _window_view(raw_pad, 20, row_positions)
    w_close20 = _window_view(close_pad, 20, row_positions)
    raw_ok20 = np.all(np.isfinite(w_raw20) & (w_raw20 > 0), axis=1)
    close_ok20 = np.all(np.isfinite(w_close20) & (w_close20 > 0), axis=1)
    basis_ok20 = raw_ok20 | (RAW_PRICE_FALLBACK & close_ok20)
    price20 = np.where(raw_ok20[:, None], w_raw20, w_close20)
    amounts20 = np.where(basis_ok20[:, None], w_vol20 * price20 * 100.0 / 1e8, np.nan)
    max_amount20 = np.where(np.isfinite(amounts20), amounts20, -np.inf).max(axis=1)
    amount_ok = basis_ok20 & np.all(np.isfinite(amounts20), axis=1) & (max_amount20 <= 1000.0)
    out["amount_yi"][row_idx] = np.where(amount_ok, amounts20[:, -1], np.nan)
    return out


def _share_features(
    inputs: AttackInputs, days: list[str], codes: tuple[str, ...]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    rows_count = len(days)
    columns = len(codes)
    signal_keys = np.asarray([_date_key(day) for day in days], dtype=np.int64)
    flow_z = np.full((rows_count, columns), np.nan, dtype=np.float64)
    last_norm = np.full((rows_count, columns), np.nan, dtype=np.float64)
    last_raw = np.full((rows_count, columns), np.nan, dtype=np.float64)
    has_last = np.zeros((rows_count, columns), dtype=bool)
    for column, code in enumerate(codes):
        shares = inputs.shares.get(code)
        if shares is None or len(shares.date_keys) == 0:
            continue
        position = np.searchsorted(shares.date_keys, signal_keys, side="left")
        pad_norm = np.concatenate([np.full(60, np.nan), shares.normalized])
        pad_raw = np.concatenate([np.full(60, np.nan), shares.raw])
        window_norm = np.lib.stride_tricks.sliding_window_view(pad_norm, 60)[position]
        window_raw = np.lib.stride_tricks.sliding_window_view(pad_raw, 60)[position]
        norm_last = window_norm[:, -1]
        raw_last = window_raw[:, -1]
        valid_last = (position > 0) & np.isfinite(norm_last) & (norm_last != 0)
        last_norm[:, column] = norm_last
        last_raw[:, column] = raw_last
        has_last[:, column] = valid_last
        base = window_norm[:, -6]
        last = window_norm[:, -1]
        flow_valid = (position >= 6) & np.isfinite(base) & (base != 0) & np.isfinite(last)
        flow = np.where(flow_valid, last / np.where(flow_valid, base, 1.0) - 1.0, np.nan)
        prev5 = window_norm[:, :-5]
        cur5 = window_norm[:, 5:]
        pair_valid = (
            np.isfinite(prev5) & np.isfinite(cur5) & (prev5 != 0) & (cur5 != 0)
        )
        growths = np.where(pair_valid, cur5 / np.where(pair_valid, prev5, 1.0) - 1.0, 0.0)
        growth_count = pair_valid.sum(axis=1)
        growth_sum = growths.sum(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            mean_growth = growth_sum / np.where(growth_count > 0, growth_count, 1)
        diff = np.where(pair_valid, growths - mean_growth[:, None], 0.0)
        variance = (diff * diff).sum(axis=1) / np.where(growth_count > 0, growth_count, 1)
        sd = np.sqrt(variance)
        eligible = (
            (position >= 21)
            & (growth_count >= 15)
            & np.isfinite(flow)
            & np.isfinite(sd)
            & (sd > 0)
        )
        with np.errstate(divide="ignore", invalid="ignore"):
            flow_z[:, column] = np.where(
                eligible, (flow - mean_growth) / np.where(sd > 0, sd, 1.0), np.nan
            )
    return flow_z, last_norm, last_raw, has_last


def _build_attack_outputs(
    inputs: AttackInputs,
    days: list[str],
    features: dict[str, np.ndarray],
    valid_basic: np.ndarray,
    raw_last: np.ndarray,
) -> list[RankingDayOutput]:
    outputs: list[RankingDayOutput] = []
    codes = inputs.codes
    for row_idx, day in enumerate(days):
        day_risk = inputs.split_risk.for_day(day)
        market_split = inputs.market_split.get(day)
        market_penalty = market_split.penalty if market_split is not None else 0.0
        basic = valid_basic[row_idx]
        aum = features["aum_yi"][row_idx]
        base_indices = np.flatnonzero(basic & np.isfinite(aum) & (aum >= DEFAULT_MIN_AUM_YI))
        amount_yi = features["amount_yi"][row_idx]
        if len(base_indices):
            positive_amounts = amount_yi[base_indices]
            positive_amounts = positive_amounts[
                np.isfinite(positive_amounts) & (positive_amounts > 0)
            ]
            if len(positive_amounts):
                ordered = np.sort(positive_amounts)
                cutoff = float(ordered[(len(ordered) - 1) // 2])
                candidate_mask = np.zeros(len(codes), dtype=bool)
                candidate_mask[base_indices] = True
                candidate_mask &= (
                    np.isfinite(amount_yi) & (amount_yi > 0) & (amount_yi >= cutoff)
                )
                candidate_indices = np.flatnonzero(candidate_mask)
            else:
                candidate_indices = base_indices
        else:
            candidate_indices = base_indices

        scored_rows: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        if len(candidate_indices):
            desc_values = {
                name: features[name][row_idx, candidate_indices]
                for name in ("dd60", "r250", "z20", "flow_z_60", "amount_z_60", "zero_cross_age")
            }
            vol20_vals = features["vol20"][row_idx, candidate_indices]
            dd250_vals = features["dd250"][row_idx, candidate_indices]
            z_values = {
                name: rank_z(desc_values[name]) for name in _CORE_FEATURES
            }
            penalties = np.where(
                np.isfinite(vol20_vals)
                & np.isfinite(dd250_vals)
                & (vol20_vals >= _HIGH_VOL_MIN)
                & (dd250_vals >= _HIGH_POS_DRAWDOWN),
                _HIGH_VOL_PENALTY,
                0.0,
            )
            candidate_codes = [codes[int(index)] for index in candidate_indices]
            candidate_industries = [
                inputs.split_risk.industry_of(code) for code in candidate_codes
            ]
            candidate_boards = [
                inputs.split_risk.board_of(code) for code in candidate_codes
            ]
            candidate_exposures = [
                inputs.split_risk.exposure_of(code) for code in candidate_codes
            ]
            split_details = [
                day_risk.penalty_hit_detail(
                    industry=industry,
                    board=board,
                    exposures=exposures,
                )
                for industry, board, exposures in zip(
                    candidate_industries,
                    candidate_boards,
                    candidate_exposures,
                )
            ]
            split_actives = [detail[0] for detail in split_details]
            split_exposures = [detail[1] for detail in split_details]
            split_penalties = np.asarray(
                [active.penalty if active is not None else 0.0 for active in split_actives],
                dtype=np.float64,
            )
            bear_details: list[tuple[Any, Any]] = []
            if day_risk.bear_market:
                for index, (industry, board, exposures) in enumerate(
                    zip(candidate_industries, candidate_boards, candidate_exposures)
                ):
                    if split_actives[index] is None:
                        bear_details.append(
                            day_risk.would_be_penalty_hit_detail(
                                industry=industry,
                                board=board,
                                exposures=exposures,
                            )
                        )
                    else:
                        bear_details.append((None, None))
            else:
                bear_details = [(None, None)] * len(candidate_codes)
            bear_actives = [detail[0] for detail in bear_details]
            bear_exposures = [detail[1] for detail in bear_details]
            raw_scores = np.zeros(len(candidate_indices), dtype=np.float64)
            for name in _CORE_FEATURES:
                raw_scores += _CORE_WEIGHTS[name] * z_values[name]
            raw_scores -= penalties
            raw_scores -= split_penalties
            raw_scores -= market_penalty
            rounded_scores = np.array([round(float(value), 6) for value in raw_scores])
            order = np.argsort(-rounded_scores, kind="mergesort")
            for rank_index, pos_in_candidates in enumerate(order, 1):
                code = codes[int(candidate_indices[pos_in_candidates])]
                score = float(rounded_scores[pos_in_candidates])
                values = {
                    name: float(desc_values[name][pos_in_candidates]) for name in _CORE_FEATURES
                }
                z_map = {
                    name: float(z_values[name][pos_in_candidates]) for name in _CORE_FEATURES
                }
                vol20_val = float(vol20_vals[pos_in_candidates])
                dd250_val = float(dd250_vals[pos_in_candidates])
                active = split_actives[pos_in_candidates]
                industry = candidate_industries[pos_in_candidates]
                board = candidate_boards[pos_in_candidates]
                split_exposure = split_exposures[pos_in_candidates]
                bear_active = bear_actives[pos_in_candidates]
                bear_exposure = bear_exposures[pos_in_candidates]
                split_penalty = active.penalty if active is not None else 0.0
                split_kind = active.kind if active is not None else None
                split_industry = (
                    active.industry
                    if active is not None and active.kind == "industry"
                    else None
                )
                factors = _factor_rows(
                    values,
                    z_map,
                    vol20_val,
                    dd250_val,
                    active,
                    split_exposure,
                    market_split,
                    bear_active,
                    bear_exposure,
                )
                row = {
                    "strategy": "attack",
                    "signal_date": day,
                    "code": code,
                    "score": score,
                    "rank": rank_index,
                    "in_pool": 1,
                    "status": "candidate",
                    "shares_through": inputs.shares_through.get(day),
                    "qfq_revision": inputs.qfq_revision,
                    "rule_version": ATTACK_RULE_VERSION,
                    "generated_at": None,
                }
                scored_rows.append(
                    (
                        score,
                        row,
                        {
                            "stage_text": "策略评分池",
                            "core_factors": factors,
                            "industry": industry,
                            "industry_label": inputs.split_risk.industry_label_of(industry),
                            "board": board,
                            "board_label": inputs.split_risk.board_label_of(board),
                            "split_kind": split_kind,
                            "split_industry": split_industry,
                            "split_industry_label": inputs.split_risk.industry_label_of(split_industry),
                            "split_exposure": split_exposure,
                            "split_penalty": split_penalty,
                            "split_risk": split_status_payload(
                                day_risk,
                                active,
                                split_exposure,
                                bear_active,
                                bear_exposure,
                            ),
                            "market_split": (
                                market_split.to_dict() if market_split is not None else None
                            ),
                        },
                    )
                )

        rows = tuple(item[1] for item in scored_rows)
        details = {item[1]["code"]: item[2] for item in scored_rows}
        run = {
            "strategy": "attack",
            "signal_date": day,
            "status": "ok" if rows else "empty",
            "rows_total": len(rows),
            "universe": int(inputs.universe.get(day, 0)),
            "shares_through": inputs.shares_through.get(day),
            "qfq_revision": inputs.qfq_revision,
            "rule_version": ATTACK_RULE_VERSION,
            "data_through": inputs.data_through.get(day),
            "duration_ms": None,
            "error": None,
            "generated_at": None,
        }
        outputs.append(
            RankingDayOutput(
                strategy="attack",
                signal_date=day,
                rows=rows,
                detail={
                    "scored": len(rows),
                    "details": details,
                    "split_risk_day": day_split_risk_payload(day_risk),
                    "market_split": (
                        market_split.to_dict() if market_split is not None else None
                    ),
                },
                run=run,
            )
        )
    return outputs


def compute_attack_days(inputs: AttackInputs, days: list[str]) -> list[RankingDayOutput]:
    """计算 chunk 内每日进攻排名（未落库；generated_at 由 runner 填充）。"""
    if not days:
        return []
    codes = inputs.codes
    (
        _grid_calendar,
        close_grid,
        raw_grid,
        volume_grid,
        zero_grid,
        gap_mask,
        row_positions,
        _day_positions,
        _relative_positions,
        _bounds,
    ) = _build_dense_grid(inputs, days)
    dense = _dense_bar_features(
        close_grid, raw_grid, volume_grid, zero_grid, row_positions, len(codes)
    )
    features = dense["features"]
    valid_basic = dense["valid_basic"]
    raw_last = raw_grid[row_positions]
    close_last = close_grid[row_positions]
    signal_keys = np.asarray([_date_key(day) for day in days], dtype=np.int64)

    # 停牌/有缺口的标的：逐标的用自身 K 线窗口覆盖密集网格结果。
    for column in np.flatnonzero(gap_mask):
        code = codes[int(column)]
        bars = inputs.bars.get(code)
        if bars is None:
            continue
        exact = _exact_gap_features(bars, signal_keys)
        valid_basic[:, column] = exact["basic"] > 0
        for name in ("dd60", "z20", "r250", "amount_z_60", "vol20", "dd250", "amount_yi"):
            features[name][:, column] = exact[name]
        # r5/r20 不是核心特征，但保留精确值以备后续扩展（这里只覆盖已用字段）。

    flow_z, last_norm, last_raw, has_last = _share_features(inputs, days, codes)
    features["flow_z_60"] = flow_z
    raw_price = np.where(
        np.isfinite(raw_last) & (raw_last > 0),
        raw_last,
        np.where(RAW_PRICE_FALLBACK & np.isfinite(close_last) & (close_last > 0), close_last, np.nan),
    )
    use_raw_shares = (
        np.isfinite(raw_price)
        & (raw_price > 0)
        & np.isfinite(last_raw)
        & (last_raw != 0)
    )
    aum_shares = np.where(use_raw_shares, last_raw, last_norm)
    aum_valid = (
        has_last
        & np.isfinite(raw_price)
        & (raw_price > 0)
        & np.isfinite(aum_shares)
        & (aum_shares != 0)
    )
    features["aum_yi"] = np.where(aum_valid, raw_price * aum_shares, np.nan)
    return _build_attack_outputs(inputs, days, features, valid_basic, raw_last)
