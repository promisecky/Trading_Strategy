"""三个独立 NumPy 任务（宏观/每日排名/全天候事实）与旧实现的等价性测试。"""

from __future__ import annotations

import json
import math
import sqlite3
import zlib
from datetime import date, timedelta

import numpy as np

from pentad.composition import ensure_schemas
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.numpy_tasks.facts import BatchFactsRepository
from pentad.finance.macro import build as macro_build
from pentad.finance.macro import numpy_task as macro_numpy
from pentad.finance.rankings import build as ranking_build
from pentad.finance.rankings.numpy_tasks import run_rankings_numpy


def _base_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    return conn


def _business_days(start: date, count: int) -> list[str]:
    days: list[str] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def test_macro_numpy_matches_pandas_build(monkeypatch) -> None:
    ensure_schemas()
    conn = _base_conn()
    days = _business_days(date(2025, 1, 6), 90)
    index_closes = {
        day: 4000.0 + idx * 3.0 + (idx % 7) * 5.0 for idx, day in enumerate(days)
    }
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(day,) for day in days])
        for code_index, code in enumerate(("510300", "510310", "512880")):
            conn.execute(
                "INSERT INTO etfs (code, name, fund_type, status) "
                "VALUES (?, ?, '指数型-股票', 'active')",
                (code, f"测试ETF{code_index}"),
            )
            rows = []
            for idx, day in enumerate(days):
                close = 2.0 + code_index * 0.5 + idx * 0.01 + math.sin(idx / 4 + code_index) * 0.05
                rows.append((day, code, close, close))
            conn.executemany(
                "INSERT INTO etf_daily (date, code, close, raw_close) VALUES (?, ?, ?, ?)",
                rows,
            )
        conn.executemany(
            "INSERT INTO index_daily (date, code, close) VALUES (?, '000300', ?)",
            [(day, close) for day, close in index_closes.items()],
        )
    growth = {day: (0.12 if idx % 2 else -0.03) for idx, day in enumerate(days)}
    monkeypatch.setattr(
        macro_build, "build_theme_share_growth_series", lambda _conn, _calendar: growth
    )
    monkeypatch.setattr(
        macro_numpy, "build_theme_share_growth_series", lambda _conn, _calendar: growth
    )
    macro_build.rebuild_macro(conn, start=days[0], end=days[-1])
    old_rows = {
        row["signal_date"]: dict(row)
        for row in conn.execute("SELECT * FROM fact_macro_daily ORDER BY signal_date")
    }
    result = macro_numpy.rebuild_macro_numpy(conn, start=days[0], end=days[-1])
    assert result["rows"] == len(old_rows)
    new_rows = {
        row["signal_date"]: dict(row)
        for row in conn.execute("SELECT * FROM fact_macro_daily ORDER BY signal_date")
    }
    assert sorted(old_rows) == sorted(new_rows)
    for day in old_rows:
        old = {k: v for k, v in old_rows[day].items() if k != "generated_at"}
        new = {k: v for k, v in new_rows[day].items() if k != "generated_at"}
        assert old == new, (day, old, new)
    conn.close()


def _ranking_conn(seed: int) -> sqlite3.Connection:
    conn = _base_conn()
    days = _business_days(date(2025, 1, 6), 90)
    rng = np.random.default_rng(seed)
    index_closes = 4000.0 * np.cumprod(1 + rng.normal(0.0002, 0.011, len(days)))
    codes = [f"51{index:04d}" for index in range(25)]
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(day,) for day in days])
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, status) "
            "VALUES (?, ?, '指数型-股票', 'active')",
            [(code, f"测试股票ETF{index}") for index, code in enumerate(codes)],
        )
        conn.executemany(
            "INSERT INTO index_daily (date, code, close) VALUES (?, '000300', ?)",
            [(day, float(close)) for day, close in zip(days, index_closes)],
        )
        for code_index, code in enumerate(codes):
            base = 1.5 + code_index * 0.08
            returns = rng.normal(0.0003 + code_index * 0.00002, 0.012, len(days))
            closes = base * np.cumprod(1 + returns)
            shares = 8.0 * np.cumprod(1 + rng.normal(0.0001, 0.004, len(days)))
            volumes = 2_000_000 * (1 + 0.1 * np.sin(np.arange(len(days)) / 5 + code_index))
            conn.executemany(
                "INSERT INTO etf_daily (date, code, close, raw_close, volume) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (day, code, float(close), float(close), float(volume))
                    for day, close, volume in zip(days, closes, volumes)
                ],
            )
            conn.executemany(
                "INSERT INTO etf_shares (date, code, shares_yi) VALUES (?, ?, ?)",
                [
                    (day, code, float(value))
                    for day, value in zip(days, shares)
                ],
            )
    return conn


def test_rankings_numpy_matches_single_day_build() -> None:
    target_days = _business_days(date(2025, 1, 6), 90)[-3:]
    old_conn = _ranking_conn(7)
    new_conn = _ranking_conn(7)
    for day in target_days:
        ranking_build.build_day(old_conn, day)
    run_rankings_numpy(new_conn, target_days[0], target_days[-1])
    columns = (
        "strategy, signal_date, code, score, rank, in_pool, status, shares_through, "
        "qfq_revision, rule_version"
    )
    old_rows = {
        (row["strategy"], row["signal_date"], row["code"]): tuple(row)
        for row in old_conn.execute(
            f"SELECT {columns} FROM ranking_daily WHERE signal_date BETWEEN ? AND ?",
            (target_days[0], target_days[-1]),
        )
    }
    new_rows = {
        (row["strategy"], row["signal_date"], row["code"]): tuple(row)
        for row in new_conn.execute(
            f"SELECT {columns} FROM ranking_daily WHERE signal_date BETWEEN ? AND ?",
            (target_days[0], target_days[-1]),
        )
    }
    assert old_rows == new_rows
    old_runs = {
        (row["strategy"], row["signal_date"]): tuple(row)
        for row in old_conn.execute(
            "SELECT strategy, signal_date, status, rows_total, universe, shares_through, "
            "qfq_revision, rule_version, data_through FROM ranking_run "
            "WHERE signal_date BETWEEN ? AND ?",
            (target_days[0], target_days[-1]),
        )
    }
    new_runs = {
        (row["strategy"], row["signal_date"]): tuple(row)
        for row in new_conn.execute(
            "SELECT strategy, signal_date, status, rows_total, universe, shares_through, "
            "qfq_revision, rule_version, data_through FROM ranking_run "
            "WHERE signal_date BETWEEN ? AND ?",
            (target_days[0], target_days[-1]),
        )
    }
    assert old_runs == new_runs
    for strategy in ("attack", "defense"):
        day = target_days[-1]
        old_blob = old_conn.execute(
            "SELECT payload FROM ranking_detail_daily WHERE strategy=? AND signal_date=?",
            (strategy, day),
        ).fetchone()[0]
        new_blob = new_conn.execute(
            "SELECT payload FROM ranking_detail_daily WHERE strategy=? AND signal_date=?",
            (strategy, day),
        ).fetchone()[0]
        old_payload = json.loads(zlib.decompress(old_blob))
        new_payload = json.loads(zlib.decompress(new_blob))
        assert old_payload["scored"] == new_payload["scored"]
        assert set(old_payload["details"]) == set(new_payload["details"])
        if strategy == "defense":
            assert old_payload["details"] == new_payload["details"]
    old_conn.close()
    new_conn.close()


def test_batch_facts_quotes_match_repository_fallback() -> None:
    conn = _base_conn()
    with conn:
        conn.executemany(
            "INSERT INTO trade_calendar (date) VALUES (?)",
            [("2026-01-05",), ("2026-01-06",), ("2026-01-07",)],
        )
        conn.executemany(
            "INSERT INTO etf_daily (date, code, close) VALUES (?, ?, ?)",
            [
                ("2026-01-05", "510300", 4.0),
                ("2026-01-06", "510300", 4.1),
                ("2026-01-05", "510310", 2.0),
                ("2026-01-07", "510310", 2.2),
                ("2026-01-06", "510500", None),
            ],
        )
    base = FactsRepository(conn)
    batch = BatchFactsRepository(
        conn, "2026-01-05", "2026-01-07", base=base, extra_codes={"510300", "510310", "510500"}
    )
    codes = {"510300", "510310", "510500", "511010"}
    for day in ("2026-01-05", "2026-01-06", "2026-01-07"):
        expected = base.quotes_for(day, codes)
        actual = batch.quotes_for(day, codes)
        assert expected == actual, day
    conn.close()


def test_numpy_rank_z_handles_ties_and_missing() -> None:
    from pentad.finance.rankings.numpy_tasks.attack import rank_z

    values = np.array([100.0, 100.0, 200.0, np.nan] + [float(300 + i) for i in range(20)])
    z = rank_z(values)
    assert z[3] == 0.0
    assert z[0] == z[1]
    # 并列取平均秩；样本数 = 23，平均秩 1.5 → ((1.5/24)-0.5)*2 = -0.875
    assert abs(z[0] - (-0.875)) < 1e-12
