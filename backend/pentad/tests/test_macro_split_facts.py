"""客观 ETF 份额拆分 L2 宏观事实：日度/滚动/明细与区间重建测试。"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from pentad.composition import ensure_schemas
from pentad.finance.macro import split_facts
from pentad.finance.macro.data import store as macro_store


def _business_days(start: date, count: int) -> list[str]:
    days: list[str] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _conn_with_events() -> tuple[sqlite3.Connection, list[str]]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    days = _business_days(date(2026, 1, 5), 30)
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(d,) for d in days])
        conn.executemany(
            "INSERT INTO etfs (code, name, status) VALUES (?, ?, 'active')",
            [("A", "拆分ETF甲"), ("B", "拆分ETF乙"), ("C", "拆分ETF丙")],
        )
        conn.executemany(
            "INSERT INTO etf_share_scale (code, date, ratio, method, detected_at) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                ("A", days[2], 2.0, "split", "2026-01-07 08:30:00"),
                ("B", days[5], 1.5, "split", "2026-01-12 08:30:00"),
                ("A", days[6], 3.0, "flow", "2026-01-13 08:30:00"),
                ("C", days[8], 0.5, "split", "2026-01-15 08:30:00"),
                ("A", days[10], 2.5, "split", "2026-01-19 08:30:00"),
                ("C", days[28], 2.0, "split", "2026-02-13 08:30:00"),
            ],
        )
    return conn, days


def test_split_facts_build_daily_rolling_and_events() -> None:
    conn, days = _conn_with_events()
    result = split_facts.rebuild_split_facts(conn, start=days[0], end=days[-1])
    assert result["rows"] == len(days)
    assert result["events"] == 4
    rows = {row["trade_date"]: row for row in macro_store.list_macro_split_facts(conn)}
    assert len(rows) == len(days)

    day0 = rows[days[0]]
    assert day0["split_event_count"] == 0
    assert day0["split_etf_count_20d"] == 0
    assert day0["split_ratio_max_20d"] is None

    day2 = rows[days[2]]
    assert day2["split_event_count"] == 1
    assert day2["split_etf_count"] == 1
    assert day2["split_ratio_sum"] == 2.0
    assert day2["split_ratio_max"] == 2.0
    assert day2["split_event_count_20d"] == 1
    assert day2["split_etf_count_20d"] == 1

    # flow 与 ratio<=1（份额合并）不计入份额拆分事实。
    day6 = rows[days[6]]
    assert day6["split_event_count"] == 0
    assert day6["split_etf_count_20d"] == 2
    assert day6["split_event_count_20d"] == 2
    assert rows[days[8]]["split_event_count"] == 0

    # 同一 ETF 在窗口内多次拆分：事件数 3，但不同 ETF 数仍为 2。
    day10 = rows[days[10]]
    assert day10["split_event_count"] == 1
    assert day10["split_ratio_sum"] == 2.5
    assert day10["split_event_count_20d"] == 3
    assert day10["split_etf_count_20d"] == 2
    assert day10["split_ratio_sum_20d"] == 6.0
    assert day10["split_ratio_max_20d"] == 2.5

    # 20 个交易日窗口含当日：第 2 日事件在第 21 日仍在窗口内，第 22 日滚出。
    assert rows[days[21]]["split_event_count_20d"] == 3
    assert rows[days[22]]["split_event_count_20d"] == 2
    assert rows[days[22]]["split_etf_count_20d"] == 2
    assert rows[days[25]]["split_event_count_20d"] == 1
    assert rows[days[28]]["split_event_count_20d"] == 2
    assert rows[days[28]]["split_ratio_sum_20d"] == 4.5

    events = macro_store.list_macro_split_events(conn)
    assert [(row["trade_date"], row["code"], row["ratio"]) for row in events] == [
        (days[2], "A", 2.0),
        (days[5], "B", 1.5),
        (days[10], "A", 2.5),
        (days[28], "C", 2.0),
    ]
    assert events[0]["name"] == "拆分ETF甲"
    latest = macro_store.latest_macro_split_fact_before(conn, days[10])
    assert latest["trade_date"] == days[9]
    assert latest["split_etf_count_20d"] == 2
    conn.close()


def test_split_facts_range_rebuild_is_idempotent_and_uses_prior_window() -> None:
    conn, days = _conn_with_events()
    split_facts.rebuild_split_facts(conn, start=days[0], end=days[-1])
    split_facts.rebuild_split_facts(conn, start=days[10], end=days[10])
    assert len(macro_store.list_macro_split_facts(conn)) == len(days)
    assert len(macro_store.list_macro_split_events(conn)) == 4
    day10 = macro_store.get_macro_split_fact(conn, days[10])
    assert day10 is not None
    assert day10["split_event_count_20d"] == 3
    assert day10["split_etf_count_20d"] == 2
    assert day10["split_ratio_sum_20d"] == 6.0
    conn.close()
