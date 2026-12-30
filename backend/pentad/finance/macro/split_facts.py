"""ETF 份额拆分的 L2 客观日度事实（宏观事实子表）。

只读取 `etf_share_scale`（`method='split' AND ratio>1`）、`trade_calendar` 与
`etfs.name`，计算并写入 `fact_macro_split_daily` / `fact_macro_split_event`：

- 日度事实：当日拆分事件数、不同 ETF 数、拆分比例合计/最大值；
- 滚动事实：截至当日、过去 20 个交易日（含当日）的拆分事件数、不同 ETF 数、
  拆分比例合计/最大值；
- 明细事实：每条拆分事件的交易日、代码、名称、比例与甄别时间；
- 不参与分类/策略判断，不写排名或全天候；
- 不含 `flow`（真实申赎）与 `ratio<=1`（份额合并），只记录份额拆分/折算放大。

排名层读取这张预计算事实表（严格早于信号日的最近一行，T+1 可用），
不在这里计算行情/热度和惩罚；事实与算法保持分离。
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any

from pentad.finance.macro.data import store as analytics_repo

SPLIT_FACT_WINDOW_DAYS = 20
SPLIT_EVENT_METHOD = "split"
SPLIT_EVENT_MIN_RATIO = 1.0


def _trade_calendar(conn: sqlite3.Connection, end: str) -> list[str]:
    return [
        str(row[0])[:10]
        for row in conn.execute(
            "SELECT date FROM trade_calendar WHERE date <= ? ORDER BY date", (end,)
        )
    ]


def _split_events(conn: sqlite3.Connection, end: str) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(
            "SELECT s.code, s.date, s.ratio, s.detected_at, e.name "
            "FROM etf_share_scale s LEFT JOIN etfs e ON e.code = s.code "
            "WHERE s.method = ? AND s.ratio > ? AND s.date <= ? "
            "ORDER BY s.date, s.code",
            (SPLIT_EVENT_METHOD, SPLIT_EVENT_MIN_RATIO, end),
        ).fetchall()
    except sqlite3.Error:
        return []
    return [
        {
            "trade_date": str(row[1])[:10],
            "code": str(row[0]),
            "name": str(row[4]) if row[4] is not None else None,
            "ratio": round(float(row[2]), 6),
            "detected_at": row[3],
        }
        for row in rows
    ]


def build_split_fact_rows(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    window_days: int = SPLIT_FACT_WINDOW_DAYS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """纯计算：返回区间内每日拆分事实与事件明细（不写库）。"""
    start_day, end_day = str(start)[:10], str(end)[:10]
    calendar = _trade_calendar(conn, end_day)
    if not calendar:
        return [], []
    events = _split_events(conn, end_day)
    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        by_day[event["trade_date"]].append(event)

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    daily_rows: list[dict[str, Any]] = []
    active_window: list[list[dict[str, Any]]] = []
    for day in calendar:
        day_events = by_day.get(day, [])
        active_window.append(day_events)
        if len(active_window) > window_days:
            active_window.pop(0)
        if day < start_day or day > end_day:
            continue
        window_events = [event for bucket in active_window for event in bucket]
        day_ratios = [float(event["ratio"]) for event in day_events]
        window_ratios = [float(event["ratio"]) for event in window_events]
        daily_rows.append(
            {
                "trade_date": day,
                "split_event_count": len(day_events),
                "split_etf_count": len({event["code"] for event in day_events}),
                "split_ratio_sum": round(sum(day_ratios), 6),
                "split_ratio_max": round(max(day_ratios), 6) if day_ratios else None,
                "split_event_count_20d": len(window_events),
                "split_etf_count_20d": len({event["code"] for event in window_events}),
                "split_ratio_sum_20d": round(sum(window_ratios), 6),
                "split_ratio_max_20d": round(max(window_ratios), 6) if window_ratios else None,
                "generated_at": now,
            }
        )
    event_rows = [
        event
        for event in events
        if start_day <= event["trade_date"] <= end_day
    ]
    return daily_rows, event_rows


def rebuild_split_facts(
    conn: sqlite3.Connection | None = None,
    *,
    start: str = "2015-01-01",
    end: str | None = None,
) -> dict[str, Any]:
    """重建 [start, end] 的客观份额拆分事实并返回行数摘要。

    只写 `fact_macro_split_daily` / `fact_macro_split_event`；事件源为已落库的
    `etf_share_scale`（`method='split' AND ratio>1`）。调用方需保证份额折算甄别
    已完成；重建流程与 RepairDerivedData 均按该顺序执行。失败不吞异常。
    """
    if conn is None:
        from pentad.core.db import get_conn

        conn = get_conn()
    analytics_repo.ensure_schema(conn)
    if end is None:
        row = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
        if row and row[0]:
            end = str(row[0])[:10]
        else:
            row = conn.execute("SELECT MAX(date) FROM trade_calendar").fetchone()
            end = str(row[0])[:10] if row and row[0] else None
    if not end:
        return {"rows": 0, "events": 0, "window_days": SPLIT_FACT_WINDOW_DAYS}
    start_day, end_day = str(start)[:10], str(end)[:10]
    daily_rows, event_rows = build_split_fact_rows(conn, start_day, end_day)
    stats = analytics_repo.replace_macro_split_facts(
        conn, start_day, end_day, daily_rows, event_rows
    )
    return {
        "rows": stats["rows"],
        "events": stats["events"],
        "start": start_day,
        "end": end_day,
        "window_days": SPLIT_FACT_WINDOW_DAYS,
    }


__all__ = [
    "SPLIT_FACT_WINDOW_DAYS",
    "SPLIT_EVENT_METHOD",
    "SPLIT_EVENT_MIN_RATIO",
    "build_split_fact_rows",
    "rebuild_split_facts",
]
