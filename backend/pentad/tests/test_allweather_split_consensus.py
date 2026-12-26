"""allweather-v8 行业过热 + 多经理拆分共识双重保护测试。"""

from __future__ import annotations

import math
import sqlite3

from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.engine.models import (
    ATTACK,
    AttackDay,
    AttackRank,
    DayFacts,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.engine.step import step_day
from pentad.finance.allweather.engine.targets.builder import build_target
from pentad.finance.rankings.split_consensus import (
    SPLIT_CONSENSUS_ACTIVE_DAYS,
    SplitConsensusDay,
    SplitConsensusSeries,
    build_active_consensus_days,
)
from pentad.finance.rankings.split_consensus_data import load_split_consensus_series


def test_episode_windows_start_once_per_consensus_and_respect_gap() -> None:
    calendar = tuple(f"d{index:03d}" for index in range(80))
    conditions = [False] * 80
    conditions[25] = True
    conditions[30] = True  # 同一 episode 内再次为真，不另开窗口
    conditions[45] = True  # 与 30 相隔 15 日，仍并入原 episode
    conditions[50] = True  # 距上一个真 20 日，仍不新开
    active = build_active_consensus_days(
        calendar,
        scan_start_index=0,
        request_start_index=0,
        request_end_index=79,
        conditions_by_industry={"semi": conditions},
    )
    assert "d025" in active and active["d025"].industries == ("semi",)
    assert "d044" in active and active["d044"].industries == ("semi",)
    assert "d045" not in active  # 原窗口只覆盖 d025..d044
    assert "d050" not in active

    conditions2 = [False] * 80
    conditions2[20] = True
    conditions2[41] = True  # 距 20 为 21 日，新 episode
    active2 = build_active_consensus_days(
        calendar,
        scan_start_index=0,
        request_start_index=0,
        request_end_index=79,
        conditions_by_industry={"comm": conditions2},
    )
    assert active2["d020"].industries == ("comm",)
    assert active2["d039"].industries == ("comm",)
    assert "d040" not in active2
    assert active2["d041"].industries == ("comm",)
    assert active2["d060"].industries == ("comm",)
    assert "d061" not in active2
    assert SPLIT_CONSENSUS_ACTIVE_DAYS == 20


def test_flags_for_day_only_marks_exposed_codes() -> None:
    series = SplitConsensusSeries(
        by_day={"2026-05-06": SplitConsensusDay("2026-05-06", ("semiconductor",))},
        exposures={
            "A": {"semiconductor": 0.60, "technology": 0.40},
            "B": {"semiconductor": 0.29, "technology": 0.71},
            "C": {"consumer": 1.0},
        },
    )
    flags = series.flags_for_day("2026-05-06", ["A", "B", "C"])
    assert flags.active is True
    assert flags.industries == ("semiconductor",)
    assert flags.affected_codes == frozenset({"A"})
    assert flags.market_factor == 0.80
    assert flags.industry_factor == 0.75
    empty = series.flags_for_day("2026-05-07", ["A"])
    assert empty.active is False
    assert empty.affected_codes == frozenset()
    assert empty.market_factor == 1.0 and empty.industry_factor == 1.0


def _consensus_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE trade_calendar (date TEXT PRIMARY KEY)")
    conn.execute("CREATE TABLE etfs (code TEXT PRIMARY KEY, name TEXT)")
    conn.execute("CREATE TABLE etf_category (code TEXT PRIMARY KEY, category TEXT, industry TEXT)")
    conn.execute("CREATE TABLE etf_industry_exposure (code TEXT, industry TEXT, weight REAL)")
    conn.execute("CREATE TABLE etf_daily (date TEXT, code TEXT, close REAL)")
    conn.execute("CREATE TABLE etf_share_scale (code TEXT, date TEXT, ratio REAL, method TEXT)")
    dates = [f"2024-{1 + index // 28:02d}-{1 + index % 28:02d}" for index in range(180)]
    conn.executemany("INSERT INTO trade_calendar(date) VALUES (?)", [(day,) for day in dates])
    codes = ["S1", "S2", "S3"]
    managers = {"S1": "半导体ETF华夏", "S2": "半导体ETF国泰", "S3": "半导体ETF易方达"}
    conn.executemany(
        "INSERT INTO etfs(code, name) VALUES (?, ?)",
        [(code, managers[code]) for code in codes],
    )
    conn.executemany(
        "INSERT INTO etf_category(code, category, industry) VALUES (?, 'industry_theme', 'semiconductor')",
        [(code,) for code in codes],
    )
    conn.executemany(
        "INSERT INTO etf_industry_exposure(code, industry, weight) VALUES (?, 'semiconductor', 1.0)",
        [(code,) for code in codes],
    )
    rows = []
    for index, day in enumerate(dates):
        close = 1.0 * (1.003 ** index)
        rows.extend((day, code, close) for code in codes)
    conn.executemany("INSERT INTO etf_daily(date, code, close) VALUES (?, ?, ?)", rows)
    event_day = dates[130]
    conn.executemany(
        "INSERT INTO etf_share_scale(code, date, ratio, method) VALUES (?, ?, 2.0, 'split')",
        [(code, event_day) for code in codes],
    )
    # 第四只暴露不足 30%，不应进入行业腿
    conn.execute("INSERT INTO etfs(code, name) VALUES ('S4', '半导体ETF测试')")
    conn.execute("INSERT INTO etf_category(code, category, industry) VALUES ('S4', 'industry_theme', 'technology')")
    conn.execute(
        "INSERT INTO etf_industry_exposure(code, industry, weight) VALUES ('S4', 'semiconductor', 0.2)"
    )
    conn.commit()
    return conn


def test_load_split_consensus_series_detects_l2_window_from_raw_tables() -> None:
    conn = _consensus_db()
    dates = [row[0] for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")]
    signal_day = dates[131]
    series = load_split_consensus_series(conn, signal_day, dates[155])
    first = series.for_day(signal_day)
    assert first.active is True
    assert first.industries == ("semiconductor",)
    flags = series.flags_for_day(signal_day, ["S1", "S2", "S3", "S4"])
    assert flags.affected_codes == frozenset({"S1", "S2", "S3"})
    # 20 个交易日窗口：signal_day(130 事件日次日) 起 20 日，之后失效
    assert series.for_day(dates[150]).active is True
    assert series.for_day(dates[151]).active is False
    # 单日回看应与区间结果一致
    single = load_split_consensus_series(conn, signal_day, signal_day)
    assert single.for_day(signal_day).industries == ("semiconductor",)
    conn.close()


def test_build_target_applies_dual_split_consensus_factors() -> None:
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
    target = build_target(
        ATTACK,
        initial_state(),
        facts,
        split_consensus_active=True,
        split_consensus_affected_codes=frozenset({"C1"}),
        split_consensus_market_factor=0.80,
        split_consensus_industry_factor=0.75,
    )
    assert math.isclose(target.weights["C1"], 0.12, abs_tol=1e-8)
    assert math.isclose(target.weights["C2"], 0.16, abs_tol=1e-8)
    assert math.isclose(sum(target.weights.values()), 0.76, abs_tol=1e-8)
    # 未触发时保持原口径
    baseline = build_target(ATTACK, initial_state(), facts)
    assert math.isclose(sum(baseline.weights.values()), 1.0, abs_tol=1e-8)


def test_step_day_exposes_dual_factors_and_cash() -> None:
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
        split_consensus_active=True,
        split_consensus_industries=("semiconductor",),
        split_consensus_affected_codes=frozenset({"C1", "C2"}),
        split_consensus_market_factor=0.80,
        split_consensus_industry_factor=0.75,
    )
    result = step_day(initial_state(), facts)
    weights = {row.code: row.weight for row in result.positions}
    assert result.split_consensus_active is True
    assert result.split_consensus_industries == ("semiconductor",)
    assert result.split_consensus_market_factor == 0.80
    assert result.split_consensus_industry_factor == 0.75
    assert math.isclose(weights["C1"], 0.12, abs_tol=1e-8)
    assert math.isclose(weights["C3"], 0.16, abs_tol=1e-8)
    assert math.isclose(result.cash_weight, 0.28, abs_tol=1e-8)


def test_store_persists_split_consensus_fields() -> None:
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
        split_consensus_active=True,
        split_consensus_industries=("semiconductor",),
        split_consensus_market_factor=0.80,
        split_consensus_industry_factor=0.75,
    )
    result = step_day(initial_state(), facts)
    save_day(conn, result, ALLWEATHER_RULE_VERSION)
    row = conn.execute(
        "SELECT split_consensus_active, split_consensus_industries, "
        "split_consensus_market_factor, split_consensus_industry_factor "
        "FROM allweather_state_daily WHERE date='2015-01-05'"
    ).fetchone()
    assert row["split_consensus_active"] == 1
    assert row["split_consensus_industries"] == "semiconductor"
    assert row["split_consensus_market_factor"] == 0.8
    assert row["split_consensus_industry_factor"] == 0.75
    conn.close()
