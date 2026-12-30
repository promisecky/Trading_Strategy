"""行业拆分风险纯规则、T+1 窗口与排名降权一致性测试。"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import numpy as np

from pentad.composition import ensure_schemas
from pentad.finance.classification.categories import BOARD_LINKED_INDUSTRIES
from pentad.finance.rankings import build as ranking_build
from pentad.finance.rankings.constants import ATTACK_RULE_VERSION
from pentad.finance.rankings.numpy_tasks import run_rankings_numpy
from pentad.finance.rankings.split_risk import (
    BOARD_PENALTY_KEY,
    BOARD_SPLIT_PENALTY,
    SPLIT_ACTIVE_DAYS,
    SPLIT_EXPOSURE_THRESHOLD,
    SPLIT_INDUSTRY_PENALTY,
    RawSplitEvent,
    build_daily_split_risk,
    evaluate_split_events,
    is_hot_split,
    manager_of,
    split_clean_trigger_days,
)
from pentad.finance.rankings.split_risk_data import load_split_risk_series


def _business_days(start: date, count: int) -> list[str]:
    days: list[str] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _raw(
    code: str,
    day: str,
    industry: str,
    manager: str,
    *,
    r60: float = 0.30,
    dd250: float = -0.05,
    bars: int = 300,
    risk_at_event: bool = False,
) -> RawSplitEvent:
    return RawSplitEvent(
        code=code,
        date=day,
        date_key=int(day.replace("-", "")),
        ratio=2.0,
        industry=industry,
        manager=manager,
        r60=r60,
        dd250=dd250,
        bars=bars,
        risk_at_event=risk_at_event,
    )


def test_hot_split_requires_runup_or_near_high() -> None:
    assert is_hot_split(0.20, -0.25, 61) is True
    assert is_hot_split(0.19, -0.09, 250) is True
    assert is_hot_split(0.19, -0.11, 250) is False
    assert is_hot_split(0.19, -0.09, 249) is False
    assert is_hot_split(0.30, None, 61) is True
    assert is_hot_split(0.30, None, 60) is False
    assert manager_of("半导体ETF华宝") == "华宝"
    assert manager_of("华宝中证全指证券公司ETF") == "华宝"
    assert manager_of("某些ETF") == ""


def test_split_event_t1_window_batch_and_bear() -> None:
    days = _business_days(date(2025, 1, 6), 60)
    raw_events = [
        # 同一基金公司同日跨行业拆分：两只都应识别为行政批量。
        _raw("510001", days[10], "semiconductor", "华宝"),
        _raw("510002", days[10], "computer", "华宝"),
        # 不同基金公司、单一行业：正常触发。
        _raw("510003", days[12], "healthcare", "华夏"),
        # 熊市拆分不触发。
        _raw("510004", days[20], "new_energy", "易方达", risk_at_event=True),
        # 不同日期但同一基金公司跨行业拆分：后一只为批量。
        _raw("510005", days[15], "consumer", "广发"),
        _raw("510006", days[17], "finance", "广发"),
    ]
    events = evaluate_split_events(raw_events, days)
    by_code = {item.code: item for item in events}
    assert by_code["510001"].manager_batch is True
    assert by_code["510002"].manager_batch is True
    assert by_code["510006"].manager_batch is True
    assert by_code["510003"].eligible is True
    assert by_code["510004"].skip_reason == "bear_market"
    assert by_code["510005"].eligible is True

    expiry = 12 + SPLIT_ACTIVE_DAYS
    signals = [days[12], days[13], days[14], days[expiry], days[expiry + 1], days[15 + SPLIT_ACTIVE_DAYS + 1]]
    risks = {
        item.day: item
        for item in build_daily_split_risk(
            signals, days, events, {days[14]: True}
        )
    }
    # T 日当天不可用，T+1 起生效。
    assert risks[days[12]].active_industries() == frozenset()
    assert risks[days[13]].active_industries() == frozenset({"healthcare"})
    # 信号日为熊市时清空全部行业降权，同时保留“若不考虑熊市原本生效”的解释信息。
    assert risks[days[14]].bear_market is True
    assert risks[days[14]].active_industries() == frozenset()
    assert [item.industry for item in risks[days[14]].would_be_active] == ["healthcare"]
    would_hit, _ = risks[days[14]].would_be_penalty_hit_detail(industry="healthcare")
    assert would_hit is not None and would_hit.industry == "healthcare"
    hc_active = risks[days[13]].for_industry("healthcare")
    assert hc_active is not None
    assert hc_active.active_from == days[13]
    assert hc_active.active_until == days[12 + SPLIT_ACTIVE_DAYS]
    assert hc_active.remaining_days == SPLIT_ACTIVE_DAYS
    assert days[12 + SPLIT_ACTIVE_DAYS] in hc_active.note
    # 生效窗口内仍生效（healthcare 与 consumer），各自过期后失效。
    assert risks[days[expiry]].active_industries() == frozenset({"consumer", "healthcare"})
    assert risks[days[expiry + 1]].active_industries() == frozenset({"consumer"})
    assert risks[days[15 + SPLIT_ACTIVE_DAYS + 1]].active_industries() == frozenset()


def test_exposure_threshold_matches_max_exposure_without_stacking() -> None:
    assert SPLIT_EXPOSURE_THRESHOLD == 0.30
    days = _business_days(date(2025, 1, 6), 30)
    events = evaluate_split_events(
        [_raw("510010", days[10], "semiconductor", "华夏")], days
    )
    risk = build_daily_split_risk([days[11]], days, events, {})[0]
    # 暴露达到阈值 0.30 命中半导体；取活跃行业中最大暴露，只返回一个行业。
    hit, exposure = risk.penalty_hit_detail(
        exposures={"semiconductor": 0.30, "resources": 0.50}
    )
    assert hit is not None and hit.industry == "semiconductor"
    assert exposure == 0.30
    # 暴露低于阈值不命中；行业未命中时仍可回退宽基联动。
    miss = risk.penalty_hit_detail(exposures={"semiconductor": 0.29})
    assert miss == (None, None)
    board, board_exposure = risk.penalty_hit_detail(
        exposures={"semiconductor": 0.29}, board="star"
    )
    assert board is not None and board.kind == "board"
    assert board_exposure is None
    # 旧单值匹配仍可用（不传 exposures）。
    legacy = risk.penalty_hit(industry="semiconductor", board="star")
    assert legacy is not None and legacy.kind == "industry"


def test_split_clean_trigger_days_are_t_plus_one_and_non_bear() -> None:
    days = _business_days(date(2025, 1, 6), 40)
    events = evaluate_split_events(
        [_raw("510010", days[10], "semiconductor", "华夏")], days
    )
    signals = [days[11], days[12], days[13]]
    risks = build_daily_split_risk(signals, days, events, {days[12]: True})
    by_day = {item.day: item for item in risks}
    assert split_clean_trigger_days(events, days, by_day) == frozenset({days[11]})


def test_board_linkage_maps_industries_and_uses_small_board_penalty() -> None:
    assert "semiconductor" in BOARD_LINKED_INDUSTRIES["star"]
    assert "new_energy" in BOARD_LINKED_INDUSTRIES["chinext"]
    assert BOARD_SPLIT_PENALTY == 0.20
    assert BOARD_SPLIT_PENALTY == SPLIT_INDUSTRY_PENALTY

    days = _business_days(date(2025, 1, 6), 60)
    events = evaluate_split_events(
        [_raw("510010", days[10], "semiconductor", "华夏")], days
    )
    risk = build_daily_split_risk([days[11]], days, events, {})[0]
    assert risk.active_industries() == frozenset({"semiconductor"})
    assert risk.active_boards() == frozenset({"star", "star_chinext"})
    assert risk.for_board("chinext") is None
    board_hit = risk.penalty_hit(None, "star")
    assert board_hit is not None and board_hit.kind == "board"
    assert board_hit.penalty == BOARD_SPLIT_PENALTY
    assert board_hit.factor_key == BOARD_PENALTY_KEY
    # 行业与宽基同时配置时行业优先，不叠加扣分。
    industry_hit = risk.penalty_hit("semiconductor", "star")
    assert industry_hit is not None and industry_hit.kind == "industry"
    assert industry_hit.penalty == SPLIT_INDUSTRY_PENALTY

    computer_events = evaluate_split_events(
        [_raw("510011", days[10], "computer", "易方达")], days
    )
    computer_risk = build_daily_split_risk([days[11]], days, computer_events, {})[0]
    assert computer_risk.active_boards() == frozenset(
        {"star", "chinext", "star_chinext"}
    )


def _split_ranking_conn(*, with_event: bool) -> tuple[sqlite3.Connection, str]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    days = _business_days(date(2025, 1, 6), 100)
    rng = np.random.default_rng(23)
    codes = [f"51{index:04d}" for index in range(25)]
    with conn:
        conn.executemany("INSERT INTO trade_calendar (date) VALUES (?)", [(day,) for day in days])
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, status) "
            "VALUES (?, ?, '指数型-股票', 'active')",
            [(code, f"测试行业ETF{index:02d}") for index, code in enumerate(codes)],
        )
        conn.executemany(
            "INSERT INTO etf_category "
            "(code, category, industry, board) "
            "VALUES (?, ?, ?, ?)",
            (
                (
                    code,
                    "broad" if index == 10 else "industry_theme",
                    None
                    if index == 10
                    else "semiconductor"
                    if index < 5
                    else "computer"
                    if index < 10
                    else "other",
                    "star" if index in (9, 10) else None,
                )
                for index, code in enumerate(codes)
            ),
        )
        for code_index, code in enumerate(codes):
            base = 1.5 + code_index * 0.08
            if code_index < 5:
                returns = np.full(len(days), 0.006) + rng.normal(0, 0.004, len(days))
            else:
                returns = rng.normal(0.0002, 0.01, len(days))
            closes = base * np.cumprod(1 + returns)
            shares = 8.0 * np.cumprod(1 + rng.normal(0.0001, 0.003, len(days)))
            volumes = (4_000_000 if code_index in (9, 10) else 2_000_000) * (
                1 + 0.1 * np.sin(np.arange(len(days)) / 5 + code_index)
            )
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
                [(day, code, float(value)) for day, value in zip(days, shares)],
            )
        if with_event:
            conn.execute(
                "INSERT INTO etf_share_scale (code, date, ratio, method, detected_at) "
                "VALUES (?, ?, 2.0, 'split', ?)",
                (codes[0], days[85], f"{days[86]} 08:30:00"),
            )
    return conn, days[86]


def test_split_penalty_applies_to_industry_in_both_ranking_paths() -> None:
    base_conn, signal = _split_ranking_conn(with_event=False)
    old_conn, _ = _split_ranking_conn(with_event=True)
    new_conn, _ = _split_ranking_conn(with_event=True)

    series = load_split_risk_series(old_conn, signal, signal)
    # 行业主题 ETF 的 board 仅作归属展示，不进入宽基联动评分；只加载宽基的 board。
    assert series.boards == {"510010": "star"}
    base_rows, _ = ranking_build.build_attack_day(base_conn, signal)
    old_rows, old_detail = ranking_build.build_attack_day(old_conn, signal)
    base_scores = {row["code"]: row["score"] for row in base_rows}
    old_scores = {row["code"]: row["score"] for row in old_rows}
    # 事件 ETF 所在行业（前 5 只）统一扣 0.20；其他行业不变。
    semi_codes = [f"51{index:04d}" for index in range(5)]
    broad_code = "510010"
    assert broad_code in base_scores and broad_code in old_scores
    assert abs(
        (base_scores[broad_code] - old_scores[broad_code]) - BOARD_SPLIT_PENALTY
    ) < 1e-6
    broad_detail = old_detail["details"][broad_code]
    assert broad_detail["board"] == "star"
    assert broad_detail["board_label"] == "科创板宽基"
    assert broad_detail["split_kind"] == "board"
    assert broad_detail["split_penalty"] == BOARD_SPLIT_PENALTY
    broad_penalty_rows = [
        row for row in broad_detail["core_factors"] if row["key"] == BOARD_PENALTY_KEY
    ]
    assert len(broad_penalty_rows) == 1
    assert broad_penalty_rows[0]["contrib"] == round(-BOARD_SPLIT_PENALTY, 6)
    penalized = [code for code in semi_codes if code in base_scores and code in old_scores]
    assert penalized
    for code in penalized:
        assert abs((base_scores[code] - old_scores[code]) - SPLIT_INDUSTRY_PENALTY) < 1e-6
        factors = old_detail["details"][code]["core_factors"]
        penalty_rows = [row for row in factors if row["key"] == "industry_split_penalty"]
        assert len(penalty_rows) == 1
        assert penalty_rows[0]["contrib"] == round(-SPLIT_INDUSTRY_PENALTY, 6)
        assert old_detail["details"][code]["split_penalty"] == SPLIT_INDUSTRY_PENALTY
    for code, score in base_scores.items():
        if code in semi_codes or code == broad_code or code not in old_scores:
            continue
        assert abs(score - old_scores[code]) < 1e-9
    industry_computer_code = "510009"
    assert industry_computer_code in base_scores
    assert abs(base_scores[industry_computer_code] - old_scores[industry_computer_code]) < 1e-9

    result = run_rankings_numpy(new_conn, signal, signal, strategies=("attack",))
    assert result["attack"] == len(old_rows)
    new_rows = new_conn.execute(
        "SELECT code, score, rank, rule_version FROM ranking_daily "
        "WHERE strategy='attack' AND signal_date=? ORDER BY rank",
        (signal,),
    ).fetchall()
    old_sorted = sorted(old_rows, key=lambda row: row["rank"])
    assert [row["rule_version"] for row in old_sorted] == [ATTACK_RULE_VERSION] * len(old_sorted)
    assert [(row["code"], row["score"], row["rank"]) for row in new_rows] == [
        (row["code"], row["score"], row["rank"]) for row in old_sorted
    ]
    import json
    import zlib

    blob = new_conn.execute(
        "SELECT payload FROM ranking_detail_daily WHERE strategy='attack' AND signal_date=?",
        (signal,),
    ).fetchone()[0]
    new_detail = json.loads(zlib.decompress(blob))["details"]
    assert set(new_detail) == set(old_detail["details"])
    for code in old_detail["details"]:
        old_item = old_detail["details"][code]
        new_item = new_detail[code]
        assert old_item["industry"] == new_item["industry"]
        assert old_item["board"] == new_item["board"]
        assert old_item["split_kind"] == new_item["split_kind"]
        assert old_item["split_penalty"] == new_item["split_penalty"]
        old_penalty = [
            row
            for row in old_item["core_factors"]
            if row["key"] in ("industry_split_penalty", "board_split_penalty")
        ]
        new_penalty = [
            row
            for row in new_item["core_factors"]
            if row["key"] in ("industry_split_penalty", "board_split_penalty")
        ]
        assert old_penalty == new_penalty
    base_conn.close()
    old_conn.close()
    new_conn.close()


def test_market_split_fact_consumed_as_explicit_uniform_factor() -> None:
    base_conn, signal = _split_ranking_conn(with_event=False)
    fact_conn, _ = _split_ranking_conn(with_event=False)
    numpy_conn, _ = _split_ranking_conn(with_event=False)
    prev_day = fact_conn.execute(
        "SELECT date FROM trade_calendar WHERE date < ? ORDER BY date DESC LIMIT 1",
        (signal,),
    ).fetchone()[0]
    for conn in (fact_conn, numpy_conn):
        conn.execute(
            "INSERT INTO fact_macro_split_daily "
            "(trade_date, split_event_count, split_etf_count, split_ratio_sum, split_ratio_max, "
            " split_event_count_20d, split_etf_count_20d, split_ratio_sum_20d, "
            " split_ratio_max_20d, generated_at) "
            "VALUES (?, 1, 1, 2.0, 2.0, 6, 4, 9.0, 2.5, '2025-05-08 18:00:00')",
            (prev_day,),
        )
    base_rows, base_detail = ranking_build.build_attack_day(base_conn, signal)
    fact_rows, fact_detail = ranking_build.build_attack_day(fact_conn, signal)
    base_by_code = {row["code"]: row for row in base_rows}
    assert all(
        detail["market_split"] is None for detail in base_detail["details"].values()
    )
    assert all(
        not any(
            factor["key"] == "market_split_breadth_20d"
            for factor in detail["core_factors"]
        )
        for detail in base_detail["details"].values()
    )
    penalty = 4 * 0.01
    for row in fact_rows:
        assert abs((base_by_code[row["code"]]["score"] - row["score"]) - penalty) < 1e-6
        assert base_by_code[row["code"]]["rank"] == row["rank"]
        detail = fact_detail["details"][row["code"]]
        assert detail["market_split"]["fact_date"] == prev_day
        assert detail["market_split"]["split_etf_count_20d"] == 4
        assert detail["market_split"]["penalty"] == penalty
        factor_rows = [
            factor
            for factor in detail["core_factors"]
            if factor["key"] == "market_split_breadth_20d"
        ]
        assert len(factor_rows) == 1
        assert factor_rows[0]["kind"] == "count"
        assert factor_rows[0]["value"] == 4.0
        assert factor_rows[0]["contrib"] == round(-penalty, 6)
        assert prev_day in factor_rows[0]["note"]

    result = run_rankings_numpy(numpy_conn, signal, signal, strategies=("attack",))
    assert result["attack"] == len(fact_rows)
    numpy_rows = numpy_conn.execute(
        "SELECT code, score, rank FROM ranking_daily "
        "WHERE strategy='attack' AND signal_date=? ORDER BY rank",
        (signal,),
    ).fetchall()
    assert [(row["code"], row["score"], row["rank"]) for row in numpy_rows] == [
        (row["code"], row["score"], row["rank"])
        for row in sorted(fact_rows, key=lambda item: item["rank"])
    ]
    import json
    import zlib

    blob = numpy_conn.execute(
        "SELECT payload FROM ranking_detail_daily WHERE strategy='attack' AND signal_date=?",
        (signal,),
    ).fetchone()[0]
    numpy_detail = json.loads(zlib.decompress(blob))["details"]
    assert numpy_detail["510002"]["market_split"] == fact_detail["details"]["510002"]["market_split"]
    base_conn.close()
    fact_conn.close()
    numpy_conn.close()


def test_ranking_detail_marks_bear_cleared_and_window() -> None:
    conn, signal = _split_ranking_conn(with_event=True)
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO fact_macro_daily "
            "(signal_date, hs300_below_ma250, breadth_threshold, risk_condition) "
            "VALUES (?, 1, 0.30, 1)",
            (signal,),
        )
    rows, detail = ranking_build.build_attack_day(conn, signal)
    assert rows
    semi_code = next(
        code
        for code in detail["details"]
        if code.startswith("51") and detail["details"][code]["industry"] == "semiconductor"
    )
    item = detail["details"][semi_code]
    assert item["split_penalty"] == 0.0
    assert item["split_risk"]["status"] == "bear_cleared"
    assert item["split_risk"]["bear_market"] is True
    assert item["split_risk"]["hit"] is None
    would = item["split_risk"]["would_be_hit"]
    assert would is not None and would["kind"] == "industry"
    assert would["industry"] == "semiconductor"
    assert would["event_dates"]
    assert would["active_until"] is not None
    assert would["remaining_days"] is not None and would["remaining_days"] > 0
    assert detail["split_risk_day"]["bear_market"] is True
    assert [x["industry"] for x in detail["split_risk_day"]["would_be_industries"]] == [
        "semiconductor"
    ]
    cleared_rows = [
        row for row in item["core_factors"] if row["key"] == "split_bear_cleared"
    ]
    assert len(cleared_rows) == 1
    assert cleared_rows[0]["contrib"] == 0.0
    assert "risk_condition=1" in cleared_rows[0]["note"]

    import json
    import zlib

    numpy_conn, _ = _split_ranking_conn(with_event=True)
    with numpy_conn:
        numpy_conn.execute(
            "INSERT OR REPLACE INTO fact_macro_daily "
            "(signal_date, hs300_below_ma250, breadth_threshold, risk_condition) "
            "VALUES (?, 1, 0.30, 1)",
            (signal,),
        )
    run_rankings_numpy(numpy_conn, signal, signal, strategies=("attack",))
    blob = numpy_conn.execute(
        "SELECT payload FROM ranking_detail_daily WHERE strategy='attack' AND signal_date=?",
        (signal,),
    ).fetchone()[0]
    numpy_detail = json.loads(zlib.decompress(blob))
    assert numpy_detail["split_risk_day"] == detail["split_risk_day"]
    assert numpy_detail["details"][semi_code]["split_risk"] == item["split_risk"]
    conn.close()
    numpy_conn.close()
