"""行业拆分共识的数据库适配：读取分类、拆分事件与行情，装配成纯规则序列。

本模块只负责把 SQLite 原始/基础事实装配成 ``SplitConsensusSeries``，不修改任何表，
也不重复实现阈值/窗口判断；规则在 ``split_consensus.py``。
"""

from __future__ import annotations

import bisect
import math
import sqlite3
from array import array
from collections import defaultdict
from collections.abc import Mapping, Sequence

from pentad.finance.classification.categories import INDUSTRY_THEME
from pentad.finance.rankings.split_consensus import (
    SPLIT_CONSENSUS_PRE_SCAN_DAYS,
    SPLIT_CONSENSUS_PRICE_LOOKBACK,
    SPLIT_CONSENSUS_WINDOW,
    ConsensusSplitEvent,
    SplitConsensusSeries,
    build_active_consensus_days,
    is_industry_overheat,
    is_l2_split_consensus,
)
from pentad.finance.rankings.split_risk import manager_of

_NAN = float("nan")


def _calendar(conn: sqlite3.Connection) -> list[str]:
    try:
        return [
            str(row[0])[:10]
            for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
        ]
    except sqlite3.Error:
        return []


def _load_universe(
    conn: sqlite3.Connection,
) -> tuple[
    dict[str, list[str]],
    dict[str, str],
    dict[str, dict[str, float]],
]:
    """加载行业主题 ETF 的主行业与暴露；缺表/空表时返回空集合。"""
    try:
        rows = conn.execute(
            "SELECT code, industry FROM etf_category WHERE category=?",
            (INDUSTRY_THEME,),
        ).fetchall()
    except sqlite3.Error:
        rows = []
    category_industry = {
        str(code): (str(industry) if industry is not None else "")
        for code, industry in rows
    }
    exposure_rows: list[tuple[str, str, float]] = []
    try:
        for code, industry, weight in conn.execute(
            "SELECT code, industry, weight FROM etf_industry_exposure"
        ):
            if code not in category_industry or not industry:
                continue
            try:
                value = float(weight)
            except (TypeError, ValueError):
                continue
            if value > 0:
                exposure_rows.append((str(code), str(industry), value))
    except sqlite3.Error:
        exposure_rows = []

    exposures: dict[str, dict[str, float]] = defaultdict(dict)
    for code, industry, weight in exposure_rows:
        exposures[code][industry] = weight
    members: dict[str, list[str]] = defaultdict(list)
    code_industry: dict[str, str] = {}
    for code, fallback in category_industry.items():
        weights = exposures.get(code) or ({fallback: 1.0} if fallback else {})
        if not weights:
            continue
        primary = sorted(weights.items(), key=lambda item: (-item[1], item[0]))[0][0]
        if not primary:
            continue
        code_industry[code] = primary
        members[primary].append(code)
    for industry in members:
        members[industry].sort()
    return dict(members), code_industry, {code: dict(weights) for code, weights in exposures.items()}


def _load_closes(
    conn: sqlite3.Connection,
    codes: set[str],
    dates: Sequence[str],
) -> dict[str, array]:
    """按代码加载日期窗口内的前复权收盘价；不存在/缺表时跳过。"""
    if not codes or not dates:
        return {}
    date_index = {day: index for index, day in enumerate(dates)}
    closes: dict[str, array] = {}
    try:
        rows = conn.execute(
            "SELECT date, code, close FROM etf_daily "
            "WHERE date BETWEEN ? AND ? AND close IS NOT NULL AND close > 0",
            (dates[0], dates[-1]),
        )
        for day, code, close in rows:
            code_text = str(code)
            if code_text not in codes:
                continue
            index = date_index.get(str(day)[:10])
            if index is None:
                continue
            values = closes.get(code_text)
            if values is None:
                values = array("d", [_NAN]) * len(dates)
                closes[code_text] = values
            values[index] = float(close)
    except sqlite3.Error:
        return {}
    return closes


def _load_events(
    conn: sqlite3.Connection,
    code_industry: Mapping[str, str],
    calendar_index: Mapping[str, int],
    *,
    start_date: str,
    end_date: str,
    min_index: int,
) -> dict[str, list[ConsensusSplitEvent]]:
    """加载行业主题 ETF 的放大拆分事件（不做事后热度/资格过滤）。"""
    events: dict[str, list[ConsensusSplitEvent]] = defaultdict(list)
    try:
        rows = conn.execute(
            "SELECT s.code, s.date, e.name "
            "FROM etf_share_scale s LEFT JOIN etfs e ON e.code = s.code "
            "WHERE s.method='split' AND s.ratio > 1 AND s.date BETWEEN ? AND ?",
            (start_date, end_date),
        ).fetchall()
    except sqlite3.Error:
        return {}
    for code, day, name in rows:
        code_text = str(code)
        industry = code_industry.get(code_text)
        if not industry:
            continue
        day_text = str(day)[:10]
        day_index = calendar_index.get(day_text)
        if day_index is None or day_index < min_index:
            continue
        events[industry].append(
            ConsensusSplitEvent(
                code=code_text,
                date=day_text,
                date_index=day_index,
                industry=industry,
                manager=manager_of(str(name) if name is not None else "") or "",
            )
        )
    for items in events.values():
        items.sort(key=lambda item: (item.date_index, item.code))
    return dict(events)


def _industry_conditions(
    *,
    codes: Sequence[str],
    closes: Mapping[str, array],
    events: Sequence[ConsensusSplitEvent],
    price_start_index: int,
    scan_start_index: int,
    end_signal_index: int,
    active_price_count: int,
) -> list[bool]:
    """计算某行业在扫描信号日上的 L2 条件；返回顺序与扫描日一致。"""
    scan_len = end_signal_index - scan_start_index + 1
    members = [code for code in codes if code in closes]
    if len(members) < 3:
        return [False] * scan_len
    n = active_price_count
    first_seen: dict[str, int | None] = {}
    last_seen: dict[str, array] = {}
    returns: dict[str, array] = {}
    for code in members:
        values = closes[code]
        rets = array("d", [_NAN]) * n
        seen_arr = array("i", [-1]) * n
        last_close: float | None = None
        first: int | None = None
        seen = -1
        for index in range(n):
            value = values[index]
            if not math.isnan(value):
                if first is None:
                    first = index
                if last_close is not None and last_close > 0:
                    rets[index] = value / last_close - 1.0
                last_close = value
                seen = index
            seen_arr[index] = seen
        first_seen[code] = first
        last_seen[code] = seen_arr
        returns[code] = rets

    daily_ret = array("d", [_NAN]) * n
    active_count = array("i", [0]) * n
    for index in range(n):
        ret_sum = 0.0
        ret_count = 0
        active = 0
        for code in members:
            first = first_seen[code]
            if first is None or first > index:
                continue
            if index - last_seen[code][index] > 5:
                continue
            active += 1
            value = returns[code][index]
            if not math.isnan(value):
                ret_sum += value
                ret_count += 1
        active_count[index] = active
        if ret_count:
            daily_ret[index] = ret_sum / ret_count

    cumulative = array("d", [1.0]) * n
    current = 1.0
    for index in range(n):
        value = daily_ret[index]
        if not math.isnan(value):
            current *= 1.0 + value
        cumulative[index] = current

    event_indices = [item.date_index for item in events]
    conditions: list[bool] = []
    for signal_index in range(scan_start_index, end_signal_index + 1):
        asof_index = signal_index - 1
        local_index = asof_index - price_start_index
        if local_index < 120 or local_index >= n:
            conditions.append(False)
            continue
        r60 = cumulative[local_index] / cumulative[local_index - 60] - 1.0
        r120 = cumulative[local_index] / cumulative[local_index - 120] - 1.0
        if not is_industry_overheat(r60, r120, active_count[local_index]):
            conditions.append(False)
            continue
        lo = asof_index - SPLIT_CONSENSUS_WINDOW
        left = bisect.bisect_right(event_indices, lo)
        right = bisect.bisect_right(event_indices, asof_index)
        window = events[left:right]
        etf_codes = {item.code for item in window}
        managers = {item.manager for item in window if item.manager}
        conditions.append(is_l2_split_consensus(len(etf_codes), len(managers)))
    return conditions


def load_split_consensus_series(
    conn: sqlite3.Connection,
    start: str,
    end: str,
) -> SplitConsensusSeries:
    """加载 ``[start, end]`` 各信号日生效的行业 L2 拆分共识保护窗口。

    业务作用：为全天候事实层提供 allweather-v8 的拆分共识风险状态。
    时点约束：信号日 S 只使用 S 前一交易日及之前的行情/拆分事实；拆分事件按
    事件日 T+1 可用处理。仅当输入表缺失或区间无交易日时返回空序列；只读、不写库，
    不抛业务异常（数据不完整时自然无信号）。
    """
    start_day, end_day = str(start)[:10], str(end)[:10]
    calendar = _calendar(conn)
    calendar_index = {day: index for index, day in enumerate(calendar)}
    signal_days = [day for day in calendar if start_day <= day <= end_day]
    if not calendar or not signal_days or start_day > end_day:
        return SplitConsensusSeries()
    request_start_index = calendar_index[signal_days[0]]
    request_end_index = calendar_index[signal_days[-1]]
    scan_start_index = max(0, request_start_index - SPLIT_CONSENSUS_PRE_SCAN_DAYS)
    price_start_index = max(0, scan_start_index - SPLIT_CONSENSUS_PRICE_LOOKBACK)
    price_dates = calendar[price_start_index:request_end_index]
    if not price_dates:
        return SplitConsensusSeries()
    members, code_industry, exposures = _load_universe(conn)
    if not members:
        return SplitConsensusSeries(exposures=exposures)
    closes = _load_closes(conn, set(code_industry), price_dates)
    events_by_industry = _load_events(
        conn,
        code_industry,
        calendar_index,
        start_date=price_dates[0],
        end_date=price_dates[-1],
        min_index=price_start_index,
    )
    conditions_by_industry: dict[str, list[bool]] = {}
    for industry, codes in members.items():
        conditions_by_industry[industry] = _industry_conditions(
            codes=codes,
            closes=closes,
            events=events_by_industry.get(industry, []),
            price_start_index=price_start_index,
            scan_start_index=scan_start_index,
            end_signal_index=request_end_index,
            active_price_count=len(price_dates),
        )
    by_day = build_active_consensus_days(
        calendar,
        scan_start_index=scan_start_index,
        request_start_index=request_start_index,
        request_end_index=request_end_index,
        conditions_by_industry=conditions_by_industry,
    )
    return SplitConsensusSeries(by_day=by_day, exposures=exposures)


__all__ = ["load_split_consensus_series"]
