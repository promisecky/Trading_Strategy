"""读取 L1 ETF 份额/行情并生成行业主题份额过热的原始事实序列。

只读 `etf_category`（静态行业主题池）、`etf_shares`、`etf_share_scale`、`etf_daily`；
份额按系统既有时点口径用到 T-1 日（与排名 shares_through=T-1 一致），严格因果；
计算前先按已甄别的 split 折算事件把历史份额归一到最新口径，避免拆分/合并被误判为份额暴增。
不在静态 `etf_category` 行业主题清单中的 ETF 不纳入池。

`build_theme_share_growth_series` 返回纯粹的原始事实 G_T（20 日规模加权总份额增长率）；
分位、阈值映射与平滑属于策略层，位于 `engine/sizing.py`。
`build_theme_risk_multipliers` 保留给旧库/盘中兜底使用。

盘中预览会高频构造 FactsRepository，因此结果按数据库文件 + 数据水位 + 复权/份额折算/分类
revision + 历史变化日志水位做进程级 TTL 缓存（`:memory:` 库不缓存），并在读取时按交易日范围分批查询避免全表扫描。
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Sequence

import numpy as np

from pentad.finance.allweather.engine.factors.theme import (
    THEME_LOOKBACK_DAYS,
    THEME_MIN_CONSTITUENTS,
)
from pentad.finance.allweather.engine.sizing import theme_risk_multipliers_from_growth
from pentad.finance.classification.repositories.categories import (
    category_revision,
    industry_theme_codes,
)

_CACHE_TTL_SECONDS = 300.0
_CACHE_MAX_ENTRIES = 8
_SQL_BATCH = 500
_CACHE_LOCK = threading.Lock()
_GROWTH_CACHE: dict[tuple[object, ...], tuple[float, dict[str, float | None]]] = {}
_MULTIPLIER_CACHE: dict[tuple[object, ...], tuple[float, dict[str, float]]] = {}


def _db_file(conn: sqlite3.Connection) -> str | None:
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None
    for row in rows:
        if len(row) > 2 and str(row[1]) == "main":
            path = str(row[2] or "")
            return path or None
    return None


def _cache_key(conn: sqlite3.Connection, dates: Sequence[str]) -> tuple[object, ...] | None:
    path = _db_file(conn)
    if path is None:
        return None
    try:
        etfs_row = conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM etfs"
        ).fetchone()
        shares_row = conn.execute(
            "SELECT rowid, date FROM etf_shares ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        daily_row = conn.execute(
            "SELECT rowid, date FROM etf_daily ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        try:
            scale_row = conn.execute(
                "SELECT COUNT(*), COALESCE(MAX(detected_at), ''), COALESCE(MAX(date), '') "
                "FROM etf_share_scale"
            ).fetchone()
            scale_key = None if scale_row is None else tuple(scale_row)
        except sqlite3.Error:
            scale_key = None
        try:
            meta_rows = conn.execute(
                "SELECT key, value FROM app_meta WHERE key IN "
                "('qfq_revision', 'share_scale_revision', 'etf_category_revision') ORDER BY key"
            ).fetchall()
            meta_key = tuple((str(row[0]), str(row[1] or "")) for row in meta_rows)
        except sqlite3.Error:
            meta_key = None
        try:
            change_row = conn.execute(
                "SELECT COALESCE(MAX(id), 0) FROM etf_data_change"
            ).fetchone()
            change_key = None if change_row is None else int(change_row[0] or 0)
        except sqlite3.Error:
            change_key = None
    except sqlite3.Error:
        return None
    return (
        path,
        dates[0],
        dates[-1],
        len(dates),
        None if etfs_row is None else (etfs_row[0], etfs_row[1]),
        None if shares_row is None else (shares_row[0], str(shares_row[1])[:10]),
        None if daily_row is None else (daily_row[0], str(daily_row[1])[:10]),
        scale_key,
        meta_key,
        change_key,
        category_revision(conn),
    )


def _compute_growth_series(
    conn: sqlite3.Connection, dates: list[str]
) -> dict[str, float | None]:
    day_count = len(dates)
    try:
        codes = industry_theme_codes(conn)
    except sqlite3.Error:
        return {}
    if not codes:
        return {}

    code_index = {code: idx for idx, code in enumerate(codes)}
    date_index = {day: idx for idx, day in enumerate(dates)}
    code_count = len(codes)
    shares_flat = np.full(day_count * code_count, np.nan, dtype=np.float64)
    prices_flat = np.full(day_count * code_count, np.nan, dtype=np.float64)
    first_day, last_day = dates[0], dates[-1]
    try:
        for offset in range(0, code_count, _SQL_BATCH):
            batch = codes[offset : offset + _SQL_BATCH]
            placeholders = ",".join("?" for _ in batch)
            for day, code, shares_yi in conn.execute(
                f"SELECT date, code, shares_yi FROM etf_shares "
                f"WHERE code IN ({placeholders}) AND date BETWEEN ? AND ? AND shares_yi > 0",
                [*batch, first_day, last_day],
            ):
                row_idx = date_index.get(day)
                column_idx = code_index.get(code)
                if row_idx is not None and column_idx is not None:
                    shares_flat[row_idx * code_count + column_idx] = shares_yi
            for day, code, price in conn.execute(
                f"SELECT date, code, CASE WHEN raw_close > 0 THEN raw_close ELSE close END "
                f"FROM etf_daily "
                f"WHERE code IN ({placeholders}) AND date BETWEEN ? AND ? "
                f"AND (raw_close > 0 OR close > 0)",
                [*batch, first_day, last_day],
            ):
                row_idx = date_index.get(day)
                column_idx = code_index.get(code)
                if row_idx is not None and column_idx is not None:
                    prices_flat[row_idx * code_count + column_idx] = price
    except sqlite3.Error:
        return {}
    shares = shares_flat.reshape((day_count, code_count))
    prices = prices_flat.reshape((day_count, code_count))

    # 份额拆分/合并是口径变化，不是申购赎回：按已甄别的 split 事件把历史份额折算到最新口径，
    # 只用于算增长率；权重仍用原始份额 × 原始价格（真实规模），避免归一后的份额再配原始价错乘。
    shares_normalized = shares.copy()
    try:
        split_rows = conn.execute(
            "SELECT code, date, ratio FROM etf_share_scale WHERE method='split'"
        ).fetchall()
    except sqlite3.Error:
        split_rows = []
    for code, event_date, ratio in split_rows:
        column = code_index.get(str(code))
        if column is None or ratio is None or float(ratio) <= 0:
            continue
        cut = int(np.searchsorted(dates, str(event_date)[:10], side="left"))
        if cut > 0:
            shares_normalized[: min(cut, day_count), column] *= float(ratio)

    span = THEME_LOOKBACK_DAYS
    lag = 1
    warmup = span + lag
    raw_signal = np.full(day_count, np.nan, dtype=np.float64)
    if day_count > warmup:
        # 逐日语义不变（T 日使用 T-1 与 T-21 的份额、T-21 价格），按行分块做矩阵运算，
        # 避免 Python 每天一次布尔索引；分块控制峰值内存。
        row_count = day_count - warmup
        chunk_rows = 256
        for chunk_start in range(0, row_count, chunk_rows):
            chunk_end = min(row_count, chunk_start + chunk_rows)
            index = np.arange(warmup + chunk_start, warmup + chunk_end)
            shares_now = shares[index - lag]
            shares_base = shares[index - warmup]
            norm_now = shares_normalized[index - lag]
            norm_base = shares_normalized[index - warmup]
            price_base = prices[index - warmup]
            valid = (
                np.isfinite(shares_now)
                & np.isfinite(shares_base)
                & np.isfinite(norm_now)
                & np.isfinite(norm_base)
                & np.isfinite(price_base)
                & (shares_now > 0.0)
                & (shares_base > 0.0)
                & (norm_now > 0.0)
                & (norm_base > 0.0)
                & (price_base > 0.0)
            )
            counts = valid.sum(axis=1)
            safe_base = np.where(valid, norm_base, 1.0)
            weights = np.where(valid, shares_base * price_base, 0.0)
            growth = np.where(valid, norm_now / safe_base - 1.0, 0.0)
            numerators = (weights * growth).sum(axis=1)
            denominators = weights.sum(axis=1)
            good = (counts >= THEME_MIN_CONSTITUENTS) & (denominators > 0.0)
            raw_signal[index] = np.where(good, numerators / np.where(good, denominators, 1.0), np.nan)
    return {
        day: (None if not np.isfinite(value) else float(value))
        for day, value in zip(dates, raw_signal)
    }


def _cached_growth_series(
    conn: sqlite3.Connection, dates: list[str]
) -> dict[str, float | None]:
    key = _cache_key(conn, dates)
    now = time.monotonic()
    if key is not None:
        with _CACHE_LOCK:
            cached = _GROWTH_CACHE.get(key)
            if cached is not None and now - cached[0] < _CACHE_TTL_SECONDS:
                return dict(cached[1])
    result = _compute_growth_series(conn, dates)
    if key is not None:
        with _CACHE_LOCK:
            _GROWTH_CACHE[key] = (now, dict(result))
            if len(_GROWTH_CACHE) > _CACHE_MAX_ENTRIES:
                oldest = min(_GROWTH_CACHE, key=lambda item: _GROWTH_CACHE[item][0])
                _GROWTH_CACHE.pop(oldest, None)
    return result


def build_theme_share_growth_series(
    conn: sqlite3.Connection,
    calendar: Sequence[str],
) -> dict[str, float | None]:
    """返回逐日原始事实 G_T：行业/主题 ETF 20 日规模加权总份额增长率。

    严格因果：T 日使用 T-1 与 T-21 份额、T-21 价格作为基期权重；
    有效成分不足 10 只或数据不足的日期返回 None。不做分位、阈值映射或平滑。
    """
    dates = [str(day)[:10] for day in calendar]
    if not dates:
        return {}
    return _cached_growth_series(conn, dates)


def _compute_multipliers(conn: sqlite3.Connection, dates: list[str]) -> dict[str, float]:
    growth = _cached_growth_series(conn, dates)
    if not growth:
        return {}
    multipliers = theme_risk_multipliers_from_growth(
        [growth.get(day) for day in dates]
    )
    return dict(zip(dates, multipliers))


def build_theme_risk_multipliers(
    conn: sqlite3.Connection,
    calendar: Sequence[str],
) -> dict[str, float]:
    """按交易日历逐日生成行业/主题 ETF 份额过热乘数；数据不足日期默认 1.0。"""
    dates = [str(day)[:10] for day in calendar]
    if not dates:
        return {}
    key = _cache_key(conn, dates)
    now = time.monotonic()
    if key is not None:
        with _CACHE_LOCK:
            cached = _MULTIPLIER_CACHE.get(key)
            if cached is not None and now - cached[0] < _CACHE_TTL_SECONDS:
                return dict(cached[1])
    result = _compute_multipliers(conn, dates)
    if key is not None:
        with _CACHE_LOCK:
            _MULTIPLIER_CACHE[key] = (now, dict(result))
            if len(_MULTIPLIER_CACHE) > _CACHE_MAX_ENTRIES:
                oldest = min(_MULTIPLIER_CACHE, key=lambda item: _MULTIPLIER_CACHE[item][0])
                _MULTIPLIER_CACHE.pop(oldest, None)
    return result
