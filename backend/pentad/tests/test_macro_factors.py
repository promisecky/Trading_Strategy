"""宏观事实字段：沪深300 vol20 与行业主题份额增长原始事实的回填、读取与策略消费。"""

from __future__ import annotations

import math
import sqlite3
from datetime import date, timedelta

from pentad.composition import ensure_schemas
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.engine.factors.volatility import compute_vol20_series
from pentad.finance.allweather.engine.sizing import theme_risk_multipliers_from_growth
from pentad.finance.macro import build as macro_build
from pentad.finance.macro.data import store as macro_store


def _business_days(start: date, count: int) -> list[str]:
    days: list[str] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _base_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    return conn


def test_macro_store_persists_factor_columns() -> None:
    conn = _base_conn()
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(fact_macro_daily)")}
    assert "hs300_vol20" in columns
    assert "theme_share_growth20" in columns
    assert "theme_risk_multiplier" not in columns
    macro_store.replace_macro(
        conn,
        [
            {
                "signal_date": "2026-01-05",
                "hs300_close": 4000.0,
                "hs300_ma250": 3900.0,
                "hs300_below_ma250": False,
                "breadth60": 0.6,
                "breadth_threshold": 0.3,
                "risk_condition": False,
                "hs300_vol20": 0.185,
                "theme_share_growth20": 0.12,
            }
        ],
    )
    row = macro_store.get_macro(conn, "2026-01-05")
    assert row is not None
    assert row["hs300_vol20"] == 0.185
    assert row["theme_share_growth20"] == 0.12
    conn.close()


def test_rebuild_macro_computes_and_stores_factor_fields(monkeypatch) -> None:
    conn = _base_conn()
    days = _business_days(date(2026, 1, 5), 70)
    closes = {day: 4000.0 + index * 8.0 + (index % 5) * 3.0 for index, day in enumerate(days)}
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(day,) for day in days])
        conn.execute(
            "INSERT INTO etfs (code, name, fund_type, status) "
            "VALUES ('510300', '测试股票ETF', '指数型-股票', 'active')"
        )
        conn.executemany(
            "INSERT INTO etf_daily (date, code, close, raw_close) VALUES (?, '510300', ?, ?)",
            [(day, 4.0 + index * 0.01, 4.0 + index * 0.01) for index, day in enumerate(days)],
        )
        conn.executemany(
            "INSERT INTO index_daily (date, code, close) VALUES (?, '000300', ?)",
            [(day, close) for day, close in closes.items()],
        )

    growth = {day: (0.12 if index % 2 else -0.03) for index, day in enumerate(days)}
    monkeypatch.setattr(
        macro_build,
        "build_theme_share_growth_series",
        lambda _conn, _calendar: growth,
    )
    result = macro_build.rebuild_macro(conn, start=days[0], end=days[-1])
    assert result["rows"] > 0
    assert result["split_rows"] == len(days)
    assert conn.execute("SELECT COUNT(*) FROM fact_macro_split_daily").fetchone()[0] == len(days)

    expected_dates, expected_vols = compute_vol20_series(closes)
    expected_vol = dict(zip(expected_dates, expected_vols))
    rows = conn.execute(
        "SELECT signal_date, ret1_up_ratio, up_ratio_ma10, hs300_vol20, theme_share_growth20 "
        "FROM fact_macro_daily ORDER BY signal_date"
    ).fetchall()
    assert rows
    from pentad.finance.macro.indicator import build_up_ratio_ma10_map

    ratio_map = build_up_ratio_ma10_map(
        [(row["signal_date"], row["ret1_up_ratio"]) for row in rows]
    )
    for row in rows:
        day = row["signal_date"]
        assert row["hs300_vol20"] == expected_vol.get(day)
        assert row["theme_share_growth20"] == growth[day]
        assert row["up_ratio_ma10"] == ratio_map[day]
    assert rows[-1]["hs300_vol20"] is not None
    assert rows[-1]["up_ratio_ma10"] is not None
    assert math.isclose(rows[-1]["theme_share_growth20"], 0.12 if (len(days) - 1) % 2 else -0.03)
    # 盘后 patch 的单日范围重建：需要用到范围前已落库的 ret1_up_ratio 才能算对 10 日均值。
    last_day = rows[-1]["signal_date"]
    with conn:
        conn.execute("UPDATE fact_macro_daily SET up_ratio_ma10=NULL WHERE signal_date=?", (last_day,))
    macro_build.rebuild_macro(conn, start=last_day, end=last_day)
    restored = conn.execute(
        "SELECT up_ratio_ma10 FROM fact_macro_daily WHERE signal_date=?", (last_day,)
    ).fetchone()["up_ratio_ma10"]
    assert restored == ratio_map[last_day]
    conn.close()


def test_backfill_up_ratio_ma10_fills_existing_rows() -> None:
    conn = _base_conn()
    with conn:
        conn.executemany(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_below_ma250, breadth_threshold, risk_condition, ret1_up_ratio) "
            "VALUES (?, 0, 0.3, 0, ?)",
            [
                ("2026-01-01", 0.1),
                ("2026-01-02", 0.2),
                ("2026-01-03", 0.3),
                ("2026-01-04", 0.4),
                ("2026-01-05", 0.5),
            ],
        )
    result = macro_build.backfill_up_ratio_ma10(conn)
    assert result["rows"] == 5
    rows = conn.execute(
        "SELECT signal_date, up_ratio_ma10 FROM fact_macro_daily ORDER BY signal_date"
    ).fetchall()
    assert [row["up_ratio_ma10"] for row in rows] == [None, None, None, None, 0.3]
    conn.close()


def test_facts_repository_reads_vol20_from_macro_rows() -> None:
    conn = _base_conn()
    with conn:
        conn.executemany(
            "INSERT INTO trade_calendar (date) VALUES (?)",
            [("2026-01-06",), ("2026-01-07",), ("2026-01-08",)],
        )
        conn.execute(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, hs300_vol20, theme_share_growth20) "
            "VALUES ('2026-01-06', 4000, 3900, 0, 0.6, 0.3, 0, 0.10, 0.01)"
        )
        conn.execute(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, hs300_vol20, theme_share_growth20) "
            "VALUES ('2026-01-07', 4010, 3900, 0, 0.6, 0.3, 0, 0.40, 0.02)"
        )
        # 冲突行情：如果仍按 index_daily 重算，会得到不同结果；确保优先使用宏观字段。
        conn.executemany(
            "INSERT INTO index_daily (date, code, close) VALUES (?, '000300', ?)",
            [(day, 3000.0 + index * 50.0) for index, day in enumerate(("2026-01-06", "2026-01-07", "2026-01-08"))],
        )
    repo = FactsRepository(conn)
    assert repo.overlay_vol20("2026-01-06") == 0.10
    assert repo.overlay_vol20("2026-01-07") == 0.40
    # 2026-01-08 尚未结算，按最近宏观事实（01-07 的 vol20=0.40）前瞻读取。
    assert repo.overlay_vol20("2026-01-08") == 0.40
    assert repo.theme_share_growth20("2026-01-06") == 0.01
    assert repo.theme_share_growth20("2026-01-07") == 0.02
    # 原始增长事实历史不足 250 个有效观测时，策略层乘数保持 1.0。
    assert repo.theme_risk_multiplier("2026-01-06") == 1.0
    # 暴露路径：01-08 使用 01-07 的 vol20=0.40 → 1.0 最多减 0.2 → 0.8。
    assert repo.overlay_exposure_for_day("2026-01-08") == 0.8
    conn.close()


def test_facts_repository_derives_theme_multiplier_from_macro_growth() -> None:
    conn = _base_conn()
    days = _business_days(date(2025, 1, 6), 255)
    growth_values = [0.001 + index * 0.0001 for index in range(len(days))]
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(day,) for day in days])
        conn.executemany(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, hs300_vol20, theme_share_growth20) "
            "VALUES (?, 4000, 3900, 0, 0.6, 0.3, 0, 0.18, ?)",
            [(day, value) for day, value in zip(days, growth_values)],
        )
    repo = FactsRepository(conn)
    expected = theme_risk_multipliers_from_growth(growth_values)
    assert math.isclose(repo.theme_risk_multiplier(days[-1]), expected[-1])
    assert repo.theme_risk_multiplier(days[-1]) < 1.0
    conn.close()


def test_macro_intraday_store_and_settled_market_include_raw_factors() -> None:
    from pentad.finance.today.view import settled as settled_view

    conn = _base_conn()
    with conn:
        conn.execute(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, up_ratio_ma10, hs300_vol20, theme_share_growth20) "
            "VALUES ('2026-01-05', 4080, 4000, 0, 0.6, 0.3, 0, 0.35, 0.18, -0.012)"
        )
    macro_store.insert_macro_intraday(
        conn,
        {
            "trade_date": "2026-01-06",
            "ts": "2026-01-06 10:00:00",
            "above": 2,
            "below": 0,
            "valid": 2,
            "breadth60": 1.0,
            "up": 2,
            "down": 0,
            "flat": 0,
            "median_pct": 0.01,
            "hs300_price": 4100.0,
            "hs300_pct": 0.02,
            "up_ratio_ma10": 0.36,
            "hs300_vol20": 0.19,
            "theme_share_growth20": 0.03,
        },
    )
    points = macro_store.list_macro_intraday(conn, "2026-01-06")
    assert points[0]["up_ratio_ma10"] == 0.36
    assert points[0]["hs300_vol20"] == 0.19
    assert points[0]["theme_share_growth20"] == 0.03
    macro = settled_view.market(conn, "2026-01-05")
    assert macro["up_ratio_ma10"] == 0.35
    assert macro["hs300_vol20"] == 0.18
    assert "theme_share_growth20" not in macro
    conn.close()


def test_macro_history_includes_raw_factors_and_range() -> None:
    from pentad.finance.macro.history import macro_history

    conn = _base_conn()
    with conn:
        conn.executemany(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, up_ratio_ma10, hs300_vol20, theme_share_growth20) "
            "VALUES (?, ?, 3900, 0, 0.6, 0.3, 0, ?, ?, ?)",
            [
                ("2026-01-05", 4000, 0.30, 0.18, 0.02),
                ("2026-01-06", 4010, 0.31, 0.19, -0.01),
                ("2026-01-07", 4020, 0.32, 0.20, 0.03),
            ],
        )
        conn.executemany(
            "INSERT INTO index_daily (date, code, open, high, low, close) "
            "VALUES (?, '000300', ?, ?, ?, ?)",
            [
                ("2026-01-05", 3990, 4010, 3980, 4000),
                ("2026-01-06", 4000, 4020, 3990, 4010),
                ("2026-01-07", 4010, 4030, 4000, 4020),
            ],
        )
    rows = macro_history(conn, start="2026-01-06", end="2026-01-07")
    assert [row["date"] for row in rows] == ["2026-01-06", "2026-01-07"]
    assert rows[0]["hs300_vol20"] == 0.19
    assert rows[0]["theme_share_growth20"] == -0.01
    assert rows[1]["hs300_vol20"] == 0.20
    assert rows[0]["up_ratio_ma10"] == 0.31
    conn.close()


def test_build_up_ratio_ma10_map_uses_ten_day_window_min_five() -> None:
    from pentad.finance.macro.indicator import build_up_ratio_ma10_map

    rows = [(f"2026-01-{index + 1:02d}", value) for index, value in enumerate([0.1, 0.2, 0.3, 0.4, 0.5, 0.6])]
    result = build_up_ratio_ma10_map(rows)
    assert result["2026-01-01"] is None
    assert result["2026-01-04"] is None
    assert result["2026-01-05"] == 0.3
    assert result["2026-01-06"] == 0.35


def test_intraday_factor_helpers() -> None:
    from pentad.finance.today.sampling import intraday as intraday_mod

    conn = _base_conn()
    days = _business_days(date(2026, 1, 5), 25)
    today = _business_days(date(2026, 2, 9), 1)[0]
    closes = [(day, 4000.0 + index * 6.0) for index, day in enumerate(days)]
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(d,) for d in days])
        conn.execute("INSERT INTO trade_calendar (date) VALUES (?)", (today,))
        conn.executemany(
            "INSERT INTO index_daily (date, code, close) VALUES (?, '000300', ?)",
            closes,
        )
    live_price = 4150.0
    expected_dates, expected_vols = compute_vol20_series(
        {**dict(closes), today: live_price}
    )
    expected_vol = dict(zip(expected_dates, expected_vols))[today]
    assert math.isclose(
        intraday_mod._intraday_hs300_vol20(conn, today, live_price),
        expected_vol,
        rel_tol=0,
        abs_tol=1e-8,
    )
    conn.close()


def test_intraday_snapshot_persists_up_ratio_ma10() -> None:
    from datetime import datetime

    from pentad.finance.today.sampling import intraday as intraday_mod

    conn = _base_conn()
    today = "2026-01-15"
    prior_days = _business_days(date(2026, 1, 2), 9)
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(d,) for d in prior_days + [today]])
        conn.executemany(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, ret1_up_ratio, up_ratio_ma10) "
            "VALUES (?, 3900, 4000, 1, 0.2, 0.3, 1, 0.30, 0.30)",
            [(day,) for day in prior_days],
        )
        conn.execute(
            "INSERT INTO fact_macro_breadth (signal_date, code, name, ma59, above) "
            "VALUES ('2026-01-14', '510300', '测试ETF', 3.5, 0)"
        )
    quotes = {
        "510300": {"price": 4.0, "pct": 0.01, "time": f"{today} 10:00:00"},
        "000300": {"price": 4000.0, "pct": 0.01, "time": f"{today} 10:00:00"},
    }
    state = intraday_mod.compute(conn, now=datetime(2026, 1, 15, 10, 0), force=True, quotes=quotes)
    assert state["up_ratio_ma10"] == 0.37
    assert "theme_share_growth20" not in state
    points = macro_store.list_macro_intraday(conn, today)
    assert points and points[-1]["up_ratio_ma10"] == 0.37
    assert points[-1]["theme_share_growth20"] is None
    series = intraday_mod._series(conn, today)
    assert series[-1]["up_ratio_ma10"] == 0.37
    assert "theme_share_growth20" not in series[-1]
    conn.close()
