"""行业拆分风险的数据适配：从 SQLite 读取分类、拆分、行情与宏观事实。

与 `split_risk.py` 的纯规则配合使用：本模块只负责把数据库事实装配成
`SplitRiskSeries`，不修改任何表，也不重复实现热度/批量/熊市判断。
"""

from __future__ import annotations

import bisect
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

from pentad.finance.classification.categories import BROAD, INDUSTRY_THEME
from pentad.finance.classification.repositories import metadata as metadata_repo
from pentad.finance.rankings.split_risk import (
    SPLIT_ACTIVE_DAYS,
    SPLIT_BATCH_WINDOW,
    RawSplitEvent,
    SplitRiskSeries,
    build_daily_split_risk,
    evaluate_split_events,
    manager_of,
)


def _calendar(conn: sqlite3.Connection) -> list[str]:
    try:
        return [
            str(row[0])[:10]
            for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
        ]
    except sqlite3.Error:
        return []


def _industries(conn: sqlite3.Connection) -> dict[str, str]:
    try:
        rows = conn.execute(
            "SELECT code, industry FROM etf_category "
            "WHERE category=? AND industry IS NOT NULL AND industry != ''",
            (INDUSTRY_THEME,),
        ).fetchall()
    except sqlite3.Error:
        return {}
    return {str(row[0]): str(row[1]) for row in rows}


def _boards(conn: sqlite3.Connection) -> dict[str, str]:
    """只加载宽基 ETF 的 board；行业主题/风格 ETF 的 board 仅用于分类展示。"""
    try:
        rows = conn.execute(
            "SELECT code, board FROM etf_category "
            "WHERE category=? AND board IS NOT NULL AND board != ''",
            (BROAD,),
        ).fetchall()
    except sqlite3.Error:
        return {}
    return {str(row[0]): str(row[1]) for row in rows}


def _exposures(
    conn: sqlite3.Connection, industries: Mapping[str, str]
) -> dict[str, dict[str, float]]:
    """加载行业主题 ETF 的多行业暴露；旧库/测试无暴露表时按主行业 1.0 兜底。"""
    exposures: dict[str, dict[str, float]] = {}
    try:
        rows = conn.execute(
            "SELECT code, industry, weight FROM etf_industry_exposure"
        ).fetchall()
    except sqlite3.Error:
        rows = []
    for code, industry, weight in rows:
        code_text = str(code)
        if code_text not in industries:
            continue
        try:
            value = float(weight)
        except (TypeError, ValueError):
            continue
        if value > 0:
            exposures.setdefault(code_text, {})[str(industry)] = value
    for code, primary in industries.items():
        if code not in exposures:
            exposures[code] = {primary: 1.0}
    return exposures


def _macro_risk_rows(conn: sqlite3.Connection) -> tuple[list[str], list[bool]]:
    """返回 fact_macro_daily 的日期与 risk_condition（缺失表时为空）。"""
    try:
        rows = conn.execute(
            "SELECT signal_date, risk_condition FROM fact_macro_daily ORDER BY signal_date"
        ).fetchall()
    except sqlite3.Error:
        return [], []
    dates: list[str] = []
    values: list[bool] = []
    for row in rows:
        if row[0] is None:
            continue
        dates.append(str(row[0])[:10])
        values.append(bool(row[1]))
    return dates, values


def _risk_at(dates: Sequence[str], values: Sequence[bool], day: str) -> bool:
    if not dates:
        return False
    pos = bisect.bisect_right(dates, str(day)[:10]) - 1
    return bool(values[pos]) if pos >= 0 else False


def _event_name(conn: sqlite3.Connection, code: str) -> str:
    try:
        row = conn.execute("SELECT name FROM etfs WHERE code=?", (code,)).fetchone()
    except sqlite3.Error:
        return ""
    return str(row[0]) if row and row[0] is not None else ""


def _price_bars(
    conn: sqlite3.Connection,
    codes: Sequence[str],
    start_day: str,
    end_day: str,
) -> dict[str, tuple[list[str], list[float]]]:
    if not codes:
        return {}
    out: dict[str, tuple[list[str], list[float]]] = {}
    ordered = sorted(set(codes))
    chunk = 400
    for offset in range(0, len(ordered), chunk):
        batch = ordered[offset : offset + chunk]
        placeholders = ",".join("?" for _ in batch)
        try:
            rows = conn.execute(
                f"SELECT code, date, close FROM etf_daily "
                f"WHERE code IN ({placeholders}) AND date BETWEEN ? AND ? "
                f"AND close IS NOT NULL AND close > 0 ORDER BY code, date",
                [*batch, start_day, end_day],
            ).fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            code = str(row[0])
            dates, closes = out.setdefault(code, ([], []))
            dates.append(str(row[1])[:10])
            closes.append(float(row[2]))
    return out


def _price_stats(
    bars: Mapping[str, tuple[list[str], list[float]]],
    code: str,
    event_date: str,
) -> tuple[float | None, float | None, int]:
    """事件日前最后 60 日涨幅、250 日高点回撤、可用日线根数。"""
    entry = bars.get(code)
    if entry is None:
        return None, None, 0
    dates, closes = entry
    index = bisect.bisect_right(dates, event_date) - 1
    if index < 0:
        return None, None, 0
    bars_count = index + 1
    r60: float | None = None
    if index >= 60 and closes[index - 60] > 0:
        r60 = closes[index] / closes[index - 60] - 1.0
    dd250: float | None = None
    if bars_count >= 250:
        peak = max(closes[index - 249 : index + 1])
        if peak > 0:
            dd250 = closes[index] / peak - 1.0
    return r60, dd250, bars_count


def load_split_risk_series(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    *,
    macro_override: Mapping[str, Any] | None = None,
) -> SplitRiskSeries:
    """加载 [start, end] 各信号日的行业拆分风险。

    ``macro_override`` 仅用于盘中预览：若提供且包含 ``risk_condition``，覆盖区间
    最后一天（盘中信号日）的宏观风险状态；其他日期仍读 settled 的 fact_macro_daily。
    """
    start_day = str(start)[:10]
    end_day = str(end)[:10]
    industries = _industries(conn)
    boards = _boards(conn)
    exposures = _exposures(conn, industries)
    industry_labels = {item.value: item.label for item in metadata_repo.list_industries(conn)}
    board_labels = {item.value: item.label for item in metadata_repo.list_boards(conn)}
    board_links = metadata_repo.board_links(conn)
    try:
        calendar = _calendar(conn)
    except Exception:  # noqa: BLE001 - 只读适配层异常时退化为无风险
        calendar = []
    if not calendar or start_day > end_day:
        return SplitRiskSeries(
            industries=industries,
            by_day={},
            events=(),
            boards=boards,
            exposures=exposures,
            industry_labels=industry_labels,
            board_labels=board_labels,
        )
    signal_days = [day for day in calendar if start_day <= day <= end_day]
    if not signal_days:
        return SplitRiskSeries(
            industries=industries,
            by_day={},
            events=(),
            boards=boards,
            exposures=exposures,
            industry_labels=industry_labels,
            board_labels=board_labels,
        )

    first_pos = calendar.index(signal_days[0])
    last_day = signal_days[-1]
    event_scan_start = calendar[
        max(0, first_pos - SPLIT_ACTIVE_DAYS - SPLIT_BATCH_WINDOW - 1)
    ]
    price_start = calendar[
        max(0, first_pos - SPLIT_ACTIVE_DAYS - SPLIT_BATCH_WINDOW - 301)
    ]

    try:
        rows = conn.execute(
            "SELECT s.code, s.date, s.ratio, c.industry, e.name "
            "FROM etf_share_scale s "
            "JOIN etf_category c ON c.code = s.code "
            "JOIN etfs e ON e.code = s.code "
            "WHERE s.method='split' AND s.ratio > 1 "
            "AND c.category=? AND c.industry IS NOT NULL AND c.industry != '' "
            "AND s.date BETWEEN ? AND ? "
            "ORDER BY s.date, s.code",
            (INDUSTRY_THEME, event_scan_start, last_day),
        ).fetchall()
    except sqlite3.Error:
        rows = []
    event_rows = [row for row in rows if str(row[1])[:10] < last_day]
    event_codes = [str(row[0]) for row in event_rows]
    price_bars = _price_bars(conn, event_codes, price_start, last_day)
    macro_dates, macro_values = _macro_risk_rows(conn)

    raw_events: list[RawSplitEvent] = []
    for row in event_rows:
        code = str(row[0])
        event_date = str(row[1])[:10]
        industry = str(row[3]) if row[3] is not None else ""
        if not industry:
            continue
        name = str(row[4]) if len(row) > 4 and row[4] is not None else _event_name(conn, code)
        r60, dd250, bars_count = _price_stats(price_bars, code, event_date)
        raw_events.append(
            RawSplitEvent(
                code=code,
                date=event_date,
                date_key=int(event_date.replace("-", "")),
                ratio=float(row[2] or 0.0),
                industry=industry,
                manager=manager_of(name),
                r60=r60,
                dd250=dd250,
                bars=bars_count,
                risk_at_event=_risk_at(macro_dates, macro_values, event_date),
            )
        )
    events = evaluate_split_events(raw_events, calendar)
    signal_risk = {
        day: _risk_at(macro_dates, macro_values, day) for day in signal_days
    }
    if macro_override is not None and "risk_condition" in macro_override:
        signal_risk[last_day] = bool(macro_override.get("risk_condition"))
    daily = build_daily_split_risk(
        signal_days,
        calendar,
        events,
        signal_risk,
        board_linked_industries=board_links,
        industry_labels=industry_labels,
        board_labels=board_labels,
    )
    return SplitRiskSeries(
        industries=industries,
        by_day={item.day: item for item in daily},
        events=events,
        boards=boards,
        exposures=exposures,
        industry_labels=industry_labels,
        board_labels=board_labels,
    )


__all__ = ["load_split_risk_series"]
