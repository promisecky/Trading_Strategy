"""v5 行业/主题 ETF 份额过热 overlay：纯函数、引擎缩放与持久化。"""

from __future__ import annotations

import math

from pentad.finance.allweather.engine.factors.theme import (
    THEME_MULTIPLIER_FLOOR,
    causal_percentile_ranks,
    map_theme_rank_to_multiplier,
    smooth_theme_multipliers,
)
from pentad.finance.allweather.engine.models import (
    ATTACK,
    AttackDay,
    AttackRank,
    DayFacts,
    EngineState,
    Holding,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.engine.step import step_day


def test_theme_multiplier_mapping() -> None:
    assert map_theme_rank_to_multiplier(None) == 1.0
    assert map_theme_rank_to_multiplier(0.80) == 1.0
    assert map_theme_rank_to_multiplier(1.0) == THEME_MULTIPLIER_FLOOR
    assert math.isclose(map_theme_rank_to_multiplier(0.90), 0.75, abs_tol=1e-9)


def test_theme_rank_and_smoothing_are_causal() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    ranks = causal_percentile_ranks(values, window=3, min_obs=3)
    assert ranks[:2] == [None, None]
    assert ranks[2] == 1.0
    assert ranks[3] == 1.0
    smoothed = smooth_theme_multipliers([1.0, 0.5, 0.5, 0.5], window=3)
    assert math.isclose(smoothed[0], 1.0)
    assert math.isclose(smoothed[1], 0.75)
    assert math.isclose(smoothed[2], 2.0 / 3.0)
    assert math.isclose(smoothed[3], 0.5)


def test_theme_rank_tolerates_missing_observations() -> None:
    ranks = causal_percentile_ranks([5.0, 1.0, None, 2.0, 3.0], window=3, min_obs=3)
    assert ranks[:3] == [None, None, None]
    assert ranks[3] == 2.0 / 3.0
    assert ranks[4] == 1.0
    sparse = causal_percentile_ranks([1.0, None, None, 2.0], window=3, min_obs=3)
    assert sparse == [None, None, None, None]


def test_theme_multiplier_cache_reuses_and_invalidates(tmp_path, monkeypatch) -> None:
    import sqlite3

    from pentad.finance.allweather.data import theme_flow

    db_path = tmp_path / "theme_cache.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE etfs (code TEXT PRIMARY KEY, name TEXT, fund_type TEXT, updated_at TEXT)"
    )
    conn.execute("CREATE TABLE etf_shares (code TEXT, date TEXT, shares_yi REAL)")
    conn.execute("CREATE TABLE etf_daily (code TEXT, date TEXT, raw_close REAL, close REAL)")
    conn.execute("CREATE TABLE app_meta (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)")
    conn.execute("CREATE TABLE etf_category (code TEXT PRIMARY KEY, category TEXT, updated_at TEXT)")
    codes = [f"{800000 + i}" for i in range(12)]
    dates = [f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(290)]
    conn.executemany(
        "INSERT INTO etfs(code, name, fund_type, updated_at) VALUES (?, ?, ?, ?)",
        [(code, f"半导体ETF测试{code}", "指数型-股票", "2024-12-31 00:00:00") for code in codes],
    )
    conn.executemany(
        "INSERT INTO etf_category(code, category, updated_at) VALUES (?, 'industry_theme', ?)",
        [(code, "2024-12-31 00:00:00") for code in codes],
    )
    conn.execute(
        "INSERT INTO app_meta(key, value, updated_at) VALUES ('etf_category_revision', 'r1', ?)",
        ("2024-12-31 00:00:00",),
    )
    conn.executemany(
        "INSERT INTO etf_shares(code, date, shares_yi) VALUES (?, ?, ?)",
        [
            (code, day, 100.0 * math.exp(0.01 * index + 0.00005 * index * index))
            for code in codes
            for index, day in enumerate(dates)
        ],
    )
    conn.executemany(
        "INSERT INTO etf_daily(code, date, raw_close, close) VALUES (?, ?, ?, ?)",
        [(code, day, 1.0, 1.0) for code in codes for day in dates],
    )
    conn.commit()

    calls = {"count": 0}
    real_compute = theme_flow._compute_multipliers

    def counting_compute(connection, calendar):
        calls["count"] += 1
        return real_compute(connection, calendar)

    monkeypatch.setattr(theme_flow, "_compute_multipliers", counting_compute)

    first = theme_flow.build_theme_risk_multipliers(conn, dates)
    second = theme_flow.build_theme_risk_multipliers(conn, dates)
    assert calls["count"] == 1
    assert first == second
    assert first[dates[-1]] < 0.6

    extra_day = dates[-1][:-2] + f"{int(dates[-1][-2:]) + 1:02d}"
    dates.append(extra_day)
    extra_index = len(dates) - 1
    conn.executemany(
        "INSERT INTO etf_shares(code, date, shares_yi) VALUES (?, ?, ?)",
        [
            (code, extra_day, 100.0 * math.exp(0.01 * extra_index + 0.00005 * extra_index * extra_index))
            for code in codes
        ],
    )
    conn.executemany(
        "INSERT INTO etf_daily(code, date, raw_close, close) VALUES (?, ?, ?, ?)",
        [(code, extra_day, 1.0, 1.0) for code in codes],
    )
    conn.commit()
    third = theme_flow.build_theme_risk_multipliers(conn, dates)
    assert calls["count"] == 2
    assert third.keys() == set(dates)
    conn.close()


def _attack_state() -> EngineState:
    holdings = (
        Holding("A", "A", 0.4, 1.0, "2015-01-05", "2015-01-05"),
        Holding("B", "B", 0.4, 1.0, "2015-01-05", "2015-01-05"),
    )
    return EngineState(
        date="2015-01-05",
        state=ATTACK,
        holdings=holdings,
        cash_weight=0.2,
        nav=1.0,
        last_rebalance_date="2015-01-05",
        segment_start_date="2015-01-05",
        segment_start_nav=1.0,
        overlay_exposure=0.8,
    )


def test_step_day_multiplies_overlay_and_theme_multiplier_on_attack_target() -> None:
    calendar = (
        "2015-01-05",
        "2015-01-06",
        "2015-01-07",
        "2015-01-08",
        "2015-01-09",
    )
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    quotes = {row.code: Quote(row.code, 1.0, "2015-01-09", False) for row in ranks}
    facts = DayFacts(
        date="2015-01-09",
        calendar=calendar,
        macro=MacroDay(date="2015-01-09", risk_condition=False),
        attack=AttackDay("2015-01-09", "ok", ranks, "2015-01-09"),
        defense=None,
        quotes=quotes,
        names={},
        overlay_vol20=0.10,  # path target 1.0；prev 0.8 -> 0.9
        theme_risk_multiplier=0.5,
    )
    result = step_day(_attack_state(), facts)
    assert result.reason == "attack_rotate"
    assert result.overlay_exposure == 0.9
    assert result.theme_risk_multiplier == 0.5
    # 进攻目标 = 路径信号 0.9 × 结构乘数 0.5 = 0.45
    assert math.isclose(sum(row.weight for row in result.positions), 0.45, abs_tol=1e-8)
    assert math.isclose(result.cash_weight, 0.55, abs_tol=1e-8)


def test_step_day_default_theme_multiplier_keeps_v4_behavior() -> None:
    calendar = ("2015-01-05",)
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    quotes = {row.code: Quote(row.code, 1.0, "2015-01-05", False) for row in ranks}
    facts = DayFacts(
        date="2015-01-05",
        calendar=calendar,
        macro=MacroDay(date="2015-01-05", risk_condition=False),
        attack=AttackDay("2015-01-05", "ok", ranks, "2015-01-05"),
        defense=None,
        quotes=quotes,
        names={},
        overlay_vol20=0.10,
    )
    result = step_day(initial_state(overlay_exposure=0.8), facts)
    assert result.theme_risk_multiplier == 1.0
    assert math.isclose(sum(row.weight for row in result.positions), 0.9, abs_tol=1e-8)


def test_store_persists_theme_risk_multiplier() -> None:
    import sqlite3

    from pentad.composition import ensure_schemas
    from pentad.finance.allweather.data.store import save_day

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    calendar = ("2015-01-05",)
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    quotes = {row.code: Quote(row.code, 1.0, "2015-01-05", False) for row in ranks}
    facts = DayFacts(
        date="2015-01-05",
        calendar=calendar,
        macro=MacroDay(date="2015-01-05", risk_condition=False),
        attack=AttackDay("2015-01-05", "ok", ranks, "2015-01-05"),
        defense=None,
        quotes=quotes,
        names={},
        overlay_vol20=0.10,
        theme_risk_multiplier=0.75,
    )
    result = step_day(initial_state(), facts)
    save_day(conn, result, "allweather-v6")
    row = conn.execute(
        "SELECT theme_risk_multiplier FROM allweather_state_daily WHERE date='2015-01-05'"
    ).fetchone()
    assert row["theme_risk_multiplier"] == 0.75
    conn.close()
