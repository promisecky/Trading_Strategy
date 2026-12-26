"""防御每日排名 NumPy 计算：候选指标矩阵化 + 截面 z 分 + 相关性选择。

输入来自 `DefenseInputs`（面板一次加载）；与 `defense.build_at(with_ma60=True)` 同口径：
- 收益/波动/beta/回撤/流动性都只用 <= 信号日的数据；
- 硬底线、流动性分位、5 项 z 排名分、top3 相关性上限；
- 输出 ranking_daily 行与 ranking_detail_daily 的明细字段逐项一致。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pentad.core.config import RAW_PRICE_FALLBACK
from pentad.core.contracts import CORR_CAP
from pentad.finance.rankings.constants import DEFENSE_RULE_VERSION
from pentad.finance.rankings.defense import (
    LIQUIDITY_AMOUNT_WINDOW,
    LIQUIDITY_MIN_AMOUNT,
    LIQUIDITY_QUANTILE,
)
from pentad.finance.rankings.defense import _theme as defense_theme
from pentad.finance.rankings.numpy_tasks.models import DefenseInputs, RankingDayOutput
from pentad.finance.rankings.scoring.ranks import average_ranks

_SQRT_252 = math.sqrt(252.0)


def _rank_z(values: np.ndarray) -> np.ndarray:
    n = int(np.isfinite(values).sum())
    if n < 2:
        return np.zeros(len(values), dtype=np.float64)
    ranks = np.asarray(average_ranks([float(v) for v in values]), dtype=np.float64)
    return (ranks / (n + 1.0) - 0.5) * 2.0


def _nanmedian_columns(values: np.ndarray) -> np.ndarray:
    """按列求中位数（忽略 NaN），与 pandas Series.median 一致。"""
    if values.size == 0:
        return np.full(values.shape[1], np.nan, dtype=np.float64)
    valid = np.isfinite(values)
    counts = valid.sum(axis=0)
    sorted_values = np.sort(np.where(valid, values, np.inf), axis=0)
    safe_counts = np.where(counts > 0, counts, 1)
    lo = (safe_counts - 1) // 2
    hi = safe_counts // 2
    cols = np.arange(values.shape[1])
    low = sorted_values[lo, cols]
    high = sorted_values[hi, cols]
    return np.where(counts > 0, (low + high) / 2.0, np.nan)


def _empty_output(day: str, inputs: DefenseInputs) -> RankingDayOutput:
    run = {
        "strategy": "defense",
        "signal_date": day,
        "status": "empty",
        "rows_total": 0,
        "universe": int(inputs.universe.get(day, 0)),
        "shares_through": None,
        "qfq_revision": inputs.qfq_revision,
        "rule_version": DEFENSE_RULE_VERSION,
        "data_through": inputs.data_through.get(day),
        "duration_ms": None,
        "error": None,
        "generated_at": None,
    }
    return RankingDayOutput(
        strategy="defense",
        signal_date=day,
        rows=(),
        detail={"scored": 0, "details": {}},
        run=run,
    )


def _theme_map(inputs: DefenseInputs) -> dict[str, str]:
    return {
        code: defense_theme(inputs.code_names.get(code))
        for code in inputs.codes
    }


def compute_defense_days(
    inputs: DefenseInputs, days: list[str]
) -> list[RankingDayOutput]:
    """计算 chunk 内每日防御排名（未落库；generated_at 由 runner 填充）。"""
    if not days or not inputs.panel_dates:
        return [_empty_output(day, inputs) for day in days]
    codes = inputs.codes
    code_count = len(codes)
    if code_count == 0:
        return [_empty_output(day, inputs) for day in days]
    themes = _theme_map(inputs)
    date_to_pos = {day: idx for idx, day in enumerate(inputs.panel_dates)}
    outputs: list[RankingDayOutput] = []

    for day in days:
        end_pos = date_to_pos.get(day)
        if end_pos is None:
            outputs.append(_empty_output(day, inputs))
            continue
        close = inputs.panel_close
        close_now = close[end_pos]
        # 最近 61 行收益 -> 原始实现 hist.tail(61)，与沪深300 取交集后去掉首行。
        hist_start = max(0, end_pos - 60)
        hist_rows = np.arange(hist_start, end_pos + 1, dtype=np.int64)
        common = hist_rows[inputs.market_has[hist_rows]]
        if len(common) < 2:
            outputs.append(_empty_output(day, inputs))
            continue
        rows = common[1:]
        mkt = inputs.market_returns[rows]
        R = inputs.panel_returns[rows]  # [M, C]
        valid = np.isfinite(R) & np.isfinite(mkt)[:, None]
        n = valid.sum(axis=0)
        dn_mask = valid & (mkt < 0)[:, None]
        dn_count = dn_mask.sum(axis=0)
        safe_dn = np.where(dn_count > 0, dn_count, 1)
        down_m_sum = np.where(dn_mask, mkt[:, None], 0.0).sum(axis=0)
        down_mean = down_m_sum / safe_dn
        sum_r_dn = np.where(dn_mask, R, 0.0).sum(axis=0)
        with np.errstate(divide="ignore", invalid="ignore"):
            down_capture = (sum_r_dn / safe_dn) / np.where(down_mean != 0, down_mean, np.nan)
            down_excess = (sum_r_dn - down_m_sum) / safe_dn
        safe_n = np.where(n > 1, n, 1)
        valid_float = valid.astype(np.float64)
        mean_r = np.where(valid, R, 0.0).sum(axis=0) / safe_n
        mean_m = (mkt[:, None] * valid_float).sum(axis=0) / safe_n
        dr = np.where(valid, R - mean_r, 0.0)
        dm = np.where(valid, mkt[:, None] - mean_m, 0.0)
        cov = (dr * dm).sum(axis=0) / np.where(n > 1, n - 1, 1)
        var_m = (dm * dm).sum(axis=0) / np.where(n > 1, n - 1, 1)
        with np.errstate(divide="ignore", invalid="ignore"):
            beta = cov / np.where(var_m > 0, var_m, np.nan)
        vol = np.sqrt((dr * dr).sum(axis=0) / np.where(n > 1, n - 1, 1)) * _SQRT_252

        # dd120
        start120 = max(0, end_pos - 119)
        close_sub = close[start120 : end_pos + 1]
        peak = np.where(np.isfinite(close_sub), close_sub, -np.inf).max(axis=0)
        peak = np.where(np.isfinite(peak) & (peak > 0), peak, np.nan)
        dd120 = close_now / peak - 1.0

        # 20 日成交额中位数：按当日 260 自然日窗口计算该标的的 raw/close 口径选择。
        start_amount = max(0, end_pos - (LIQUIDITY_AMOUNT_WINDOW - 1))
        amount_raw_sub = inputs.panel_amount_raw[start_amount : end_pos + 1]
        if RAW_PRICE_FALLBACK:
            missing_in_window = (
                inputs.panel_missing_cum[end_pos + 1]
                - inputs.panel_missing_cum[int(inputs.panel_window_start[end_pos])]
            ) > 0
            amount_close_sub = inputs.panel_amount_close[
                start_amount : end_pos + 1
            ]
            amount_sub = np.where(
                missing_in_window[None, :], amount_close_sub, amount_raw_sub
            )
        else:
            amount_sub = amount_raw_sub
        liq = _nanmedian_columns(amount_sub)

        # last_pct
        if end_pos > 0:
            prev_close = close[end_pos - 1]
            with np.errstate(divide="ignore", invalid="ignore"):
                last_pct = np.where(
                    np.isfinite(prev_close)
                    & (prev_close > 0)
                    & np.isfinite(close_now),
                    close_now / prev_close - 1.0,
                    np.nan,
                )
        else:
            last_pct = np.full(code_count, np.nan, dtype=np.float64)

        ma_now = inputs.panel_ma60[end_pos]
        ma60_ok = (
            np.isfinite(ma_now) & np.isfinite(close_now) & (close_now >= ma_now)
        )

        all_finite = (
            np.isfinite(down_capture)
            & np.isfinite(down_excess)
            & np.isfinite(beta)
            & np.isfinite(vol)
            & np.isfinite(dd120)
            & np.isfinite(liq)
            & np.isfinite(down_mean)
        )
        candidate_mask = (
            inputs.panel_has_raw[end_pos]
            & (n >= 50)
            & (dn_count >= 8)
            & (down_mean != 0)
            & all_finite
            & (down_capture < 1.0)
            & (beta < 1.0)
        )
        candidate_indices = np.flatnonzero(candidate_mask)
        if not len(candidate_indices):
            outputs.append(_empty_output(day, inputs))
            continue
        liq_candidate = liq[candidate_indices]
        cutoff = float(LIQUIDITY_MIN_AMOUNT)
        if LIQUIDITY_QUANTILE is not None and len(liq_candidate):
            ordered_liq = np.sort(liq_candidate)
            idx_q = min(
                len(ordered_liq) - 1,
                max(0, int((len(ordered_liq) - 1) * LIQUIDITY_QUANTILE)),
            )
            cutoff = max(cutoff, float(ordered_liq[idx_q]))
        keep = liq_candidate >= cutoff
        candidate_indices = candidate_indices[keep]
        if not len(candidate_indices):
            outputs.append(_empty_output(day, inputs))
            continue

        dc = down_capture[candidate_indices]
        de = down_excess[candidate_indices]
        bt = beta[candidate_indices]
        vl = vol[candidate_indices]
        dd = dd120[candidate_indices]
        # 原实现先把候选指标按展示精度四舍五入写入 frame，再对四舍五入后的值做截面秩；
        # 截断/并列关系都依赖这一步，必须保持同精度。
        dc_scored = np.array([round(float(v), 4) for v in dc], dtype=np.float64)
        de_scored = np.array([round(float(v), 5) for v in de], dtype=np.float64)
        bt_scored = np.array([round(float(v), 3) for v in bt], dtype=np.float64)
        vl_scored = np.array([round(float(v), 4) for v in vl], dtype=np.float64)
        dd_scored = np.array([round(float(v), 4) for v in dd], dtype=np.float64)
        z_down_capture = _rank_z(-dc_scored)
        z_down_excess = _rank_z(de_scored)
        z_beta = _rank_z(-bt_scored)
        z_vol = _rank_z(-vl_scored)
        z_dd120 = _rank_z(dd_scored)
        scores = (
            z_down_capture + z_down_excess + z_beta + z_vol + z_dd120
        ) / 5.0
        # 同分并列时旧实现依赖 pandas sort_values(ascending=False) 的 quicksort 顺序；
        # 这里只借它决定并列顺序，保证 ranking_daily.rank 逐行一致。
        import pandas as pd

        order = pd.Series(scores).sort_values(ascending=False).index.to_numpy()

        history_start = max(0, end_pos - 119)
        history = inputs.panel_returns[history_start : end_pos + 1]
        selected_cols: list[int] = []
        selected_codes: list[str] = []
        ranking: list[dict[str, Any]] = []

        for rank_index, pos_in_candidates in enumerate(order, 1):
            col = int(candidate_indices[pos_in_candidates])
            code = codes[col]
            corr = 0.0
            corr_with: str | None = None
            if selected_cols:
                col_a = history[:, col]
                best = 0.0
                best_code: str | None = None
                for other_col in selected_cols:
                    col_b = history[:, other_col]
                    pair_mask = np.isfinite(col_a) & np.isfinite(col_b)
                    if int(pair_mask.sum()) < 60:
                        continue
                    a_values = col_a[pair_mask]
                    b_values = col_b[pair_mask]
                    a_centered = a_values - a_values.mean()
                    b_centered = b_values - b_values.mean()
                    denom = math.sqrt(
                        float((a_centered * a_centered).sum())
                        * float((b_centered * b_centered).sum())
                    )
                    if denom <= 0:
                        continue
                    value = float((a_centered * b_centered).sum() / denom)
                    if math.isfinite(value) and value > best:
                        best = value
                        best_code = codes[other_col]
                corr = best
                corr_with = best_code

            ma_ok = bool(ma60_ok[col])
            if not ma_ok:
                status, status_kind = "MA60 水下", "ma60_below"
            elif len(selected_cols) >= 3:
                status, status_kind = "top3 已满", "top3_full"
            elif not selected_cols or corr <= CORR_CAP:
                selected_cols.append(col)
                selected_codes.append(code)
                status, status_kind = "入选", "selected"
            else:
                status = f"相关性 {corr:.2f} > {CORR_CAP:.2f}"
                status_kind = "corr"

            name = inputs.code_names.get(code)
            last_pct_value = last_pct[col]
            liq_value = liq[col]
            score_value = float(scores[pos_in_candidates])
            ranking.append(
                {
                    "rank": rank_index,
                    "code": code,
                    "name": name,
                    "theme": themes.get(code, "其他"),
                    "last_pct": round(float(last_pct_value), 6)
                    if math.isfinite(float(last_pct_value))
                    else None,
                    "score": round(score_value, 4),
                    "score_parts": {
                        "down_capture": round(float(z_down_capture[pos_in_candidates]), 4),
                        "down_excess": round(float(z_down_excess[pos_in_candidates]), 4),
                        "beta": round(float(z_beta[pos_in_candidates]), 4),
                        "vol": round(float(z_vol[pos_in_candidates]), 4),
                        "dd120": round(float(z_dd120[pos_in_candidates]), 4),
                    },
                    "down_capture": round(float(dc[pos_in_candidates]), 4),
                    "down_excess": round(float(de[pos_in_candidates]), 5),
                    "beta": round(float(bt[pos_in_candidates]), 3),
                    "vol": round(float(vl[pos_in_candidates]), 4),
                    "dd120": round(float(dd[pos_in_candidates]), 4),
                    "amount_yi": round(float(liq_value) / 1e8, 2),
                    "ma60_ok": ma_ok,
                    "corr_max": round(float(corr), 3),
                    "corr_with": corr_with,
                    "selected": code in selected_codes,
                    "status": status,
                    "status_kind": status_kind,
                }
            )

        rows = tuple(
            {
                "strategy": "defense",
                "signal_date": day,
                "code": item["code"],
                "score": item["score"],
                "rank": item["rank"],
                "in_pool": 1,
                "status": item["status_kind"],
                "shares_through": None,
                "qfq_revision": inputs.qfq_revision,
                "rule_version": DEFENSE_RULE_VERSION,
                "generated_at": None,
            }
            for item in ranking
        )
        run = {
            "strategy": "defense",
            "signal_date": day,
            "status": "ok" if rows else "empty",
            "rows_total": len(rows),
            "universe": int(inputs.universe.get(day, 0)),
            "shares_through": None,
            "qfq_revision": inputs.qfq_revision,
            "rule_version": DEFENSE_RULE_VERSION,
            "data_through": inputs.data_through.get(day),
            "duration_ms": None,
            "error": None,
            "generated_at": None,
        }
        outputs.append(
            RankingDayOutput(
                strategy="defense",
                signal_date=day,
                rows=rows,
                detail={
                    "scored": len(ranking),
                    "details": {item["code"]: item for item in ranking},
                },
                run=run,
            )
        )
    return outputs
