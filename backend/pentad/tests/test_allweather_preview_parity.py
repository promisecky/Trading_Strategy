"""全天候 preview 与正式单日路径的空排名口径一致性测试。"""

from __future__ import annotations

import sqlite3

from pentad.composition import ensure_schemas
from pentad.finance.allweather import ALLWEATHER_RULE_VERSION
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.engine.models import (
    AttackDay,
    AttackRank,
    DefenseDay,
    initial_state,
)
from pentad.finance.allweather.runtime.pipeline import run_day_if_stale
from pentad.finance.allweather.runtime.preview import (
    PreviewMarketInput,
    PreviewRequest,
    build_today_preview,
)
from pentad.finance.allweather.runtime.preview.facts import (
    _attack_day,
    _defense_day,
    _macro_for_snapshot,
    _quotes,
    build_preview_input,
)
from pentad.finance.allweather.runtime.preview.models import PreviewBlocked, PreviewRankingPayload
from pentad.finance.rankings.constants import ATTACK_RULE_VERSION, DEFENSE_RULE_VERSION

DAY = "2015-01-05"


def _empty_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.execute("INSERT INTO trade_calendar (date) VALUES (?)", (DAY,))
        conn.execute(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, ret1_valid, ret1_up, ret1_down, ret1_flat, "
            " median_ret1, up_ratio_ma10, generated_at) "
            "VALUES (?, 4000, 3000, 0, 1.0, 0.3, 0, 2, 2, 0, 0, 0.0, 0.6, ?)",
            (DAY, f"{DAY} 18:30:00"),
        )
        conn.execute(
            "INSERT INTO index_daily (date, code, close) VALUES (?, '000300', 4000)",
            (DAY,),
        )
        conn.executemany(
            "INSERT INTO ranking_run "
            "(strategy, signal_date, status, rows_total, universe, rule_version, data_through, generated_at) "
            "VALUES (?, ?, 'empty', 0, 0, ?, ?, ?)",
            [
                ("attack", DAY, ATTACK_RULE_VERSION, DAY, f"{DAY} 18:30:00"),
                ("defense", DAY, DEFENSE_RULE_VERSION, DAY, f"{DAY} 18:30:00"),
            ],
        )
    return conn


def _empty_payload() -> dict:
    return {"trade_date": DAY, "live": False, "rows": []}


def test_empty_ranking_payload_is_empty_not_missing() -> None:
    present_attack, _ = _attack_day(
        DAY, PreviewRankingPayload.from_payload(_empty_payload())
    )
    missing_attack, _ = _attack_day(DAY, PreviewRankingPayload.from_payload(None))
    present_defense, _ = _defense_day(
        DAY, PreviewRankingPayload.from_payload(_empty_payload())
    )
    missing_defense, _ = _defense_day(DAY, PreviewRankingPayload.from_payload(None))

    assert present_attack.status == "empty"
    assert missing_attack.status == "missing"
    assert present_defense.status == "empty"
    assert missing_defense.status == "missing"


def test_preview_matches_run_day_if_stale_on_empty_attack_ranking() -> None:
    conn = _empty_conn()
    summary = run_day_if_stale(conn, DAY)
    assert summary["data_status"] == "blocked"
    official = conn.execute(
        "SELECT state, reason, is_rebalance, data_status, data_note "
        "FROM allweather_state_daily WHERE date=?",
        (DAY,),
    ).fetchone()
    assert official["reason"] == "blocked_attack_ranking_empty"
    assert official["state"] == "cash"

    preview = build_today_preview(
        conn,
        PreviewRequest.from_payloads(
            DAY,
            market={"trade_date": DAY, "live": False},
            attack_payload=_empty_payload(),
            defense_payload=_empty_payload(),
        ),
    )

    assert preview.status == "blocked"
    assert preview.date == DAY
    assert preview.state == official["state"]
    assert preview.reason == official["reason"]
    assert bool(preview.is_rebalance) == bool(official["is_rebalance"])
    assert preview.data_status == official["data_status"]
    assert preview.data_note == official["data_note"]
    assert preview.macro_source == "settled"
    assert preview.ranking_source == "settled"
    assert preview.engine_rule_version == ALLWEATHER_RULE_VERSION
    conn.close()


def test_preview_without_ranking_payload_still_reports_missing() -> None:
    conn = _empty_conn()
    preview = build_today_preview(
        conn,
        PreviewRequest.from_payloads(
            DAY,
            market={"trade_date": DAY, "live": False},
        ),
    )
    assert preview.reason == "blocked_attack_ranking_missing"
    assert preview.data_status == "blocked"
    conn.close()


def test_preview_quotes_cover_attack_ranks_beyond_top15() -> None:
    conn = _empty_conn()
    codes = [f"51{index:04d}" for index in range(1, 21)]
    with conn:
        conn.executemany(
            "INSERT INTO etf_daily (date, code, close, raw_close) VALUES (?, ?, ?, ?)",
            [(DAY, code, 1.0 + index, 1.0 + index) for index, code in enumerate(codes)],
        )
    repository = FactsRepository(conn)
    attack = AttackDay(
        DAY,
        "ok",
        tuple(AttackRank(code, rank) for rank, code in enumerate(codes, 1)),
        DAY,
    )
    quotes = _quotes(
        repository,
        DAY,
        initial_state(),
        attack,
        DefenseDay(DAY, "empty"),
        fetch_live=False,
    )
    assert codes[-1] in quotes
    assert quotes[codes[-1]].close == 20.0
    conn.close()


def test_preview_macro_carry_ignores_future_rows() -> None:
    conn = _empty_conn()
    with conn:
        conn.execute(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, generated_at) "
            "VALUES ('2015-01-06', 4100, 3000, 0, 1.0, 0.3, 0, '2015-01-06 18:30:00')"
        )
    macro, source = _macro_for_snapshot(
        conn,
        "2015-01-04",
        PreviewMarketInput(),
        FactsRepository(conn),
    )
    assert macro is None
    assert source == "missing"
    conn.close()


def test_preview_passes_macro_risk_condition_to_split_flags(monkeypatch) -> None:
    conn = _empty_conn()
    with conn:
        conn.execute(
            "UPDATE fact_macro_daily SET risk_condition=1 WHERE signal_date=?",
            (DAY,),
        )
    captured: dict = {}

    def fake_loader(conn, start, end, *, macro_override=None):
        captured["macro_override"] = macro_override
        from pentad.finance.rankings.split_risk import SplitRiskSeries

        return SplitRiskSeries(industries={}, by_day={}, events=())

    monkeypatch.setattr(
        "pentad.finance.rankings.split_risk_data.load_split_risk_series", fake_loader
    )
    prepared = build_preview_input(
        conn,
        PreviewRequest.from_payloads(
            DAY,
            market={"trade_date": DAY, "live": False},
            attack_payload=_empty_payload(),
            defense_payload=_empty_payload(),
        ),
    )
    assert not isinstance(prepared, PreviewBlocked)
    assert captured["macro_override"] == {"risk_condition": True}
    conn.close()


def test_preview_passes_split_consensus_flags(monkeypatch) -> None:
    conn = _empty_conn()
    from pentad.finance.rankings.split_consensus import (
        SplitConsensusDay,
        SplitConsensusSeries,
    )

    def fake_loader(conn, start, end):
        return SplitConsensusSeries(
            by_day={DAY: SplitConsensusDay(DAY, ("semiconductor",))},
            exposures={"X": {"semiconductor": 0.6}},
        )

    monkeypatch.setattr(
        "pentad.finance.rankings.split_consensus_data.load_split_consensus_series",
        fake_loader,
    )
    attack_payload = {
        "trade_date": DAY,
        "live": False,
        "rows": [{"code": "X", "attack_rank": 1, "attack_score": 1.0}],
    }
    prepared = build_preview_input(
        conn,
        PreviewRequest.from_payloads(
            DAY,
            market={"trade_date": DAY, "live": False},
            attack_payload=attack_payload,
            defense_payload=_empty_payload(),
        ),
    )
    assert not isinstance(prepared, PreviewBlocked)
    facts = prepared.facts
    assert facts.split_consensus_active is True
    assert facts.split_consensus_industries == ("semiconductor",)
    assert facts.split_consensus_affected_codes == frozenset({"X"})
    assert facts.split_consensus_market_factor == 0.80
    assert facts.split_consensus_industry_factor == 0.75
    conn.close()


def test_pure_attack_preview_matches_peer_official_blocked() -> None:
    from pentad.finance.allweather.data.store import PURE_ATTACK

    conn = _empty_conn()
    run_day_if_stale(conn, DAY)
    official = conn.execute(
        "SELECT state, reason, is_rebalance, data_status, data_note "
        "FROM strategy_state_daily WHERE strategy=? AND date=?",
        (PURE_ATTACK, DAY),
    ).fetchone()
    assert official is not None

    preview = build_today_preview(
        conn,
        PreviewRequest.from_payloads(
            DAY,
            market={"trade_date": DAY, "live": False},
            attack_payload=_empty_payload(),
            defense_payload=_empty_payload(),
            strategy=PURE_ATTACK,
        ),
    )

    assert preview.status == "blocked"
    assert preview.state == official["state"]
    assert preview.reason == official["reason"]
    assert bool(preview.is_rebalance) == bool(official["is_rebalance"])
    assert preview.data_status == official["data_status"]
    assert preview.data_note == official["data_note"]
    assert preview.engine_rule_version == ALLWEATHER_RULE_VERSION
    conn.close()


def test_pure_attack_preview_forces_bull_and_displays_actual_bear_regime() -> None:
    from pentad.finance.allweather.data.store import PURE_ATTACK

    conn = _empty_conn()
    codes = [f"51{index:04d}" for index in range(1, 6)]
    with conn:
        conn.execute(
            "UPDATE fact_macro_daily SET risk_condition=1, breadth60=0.2, "
            " hs300_close=3800, hs300_ma250=4200, hs300_below_ma250=1, "
            " up_ratio_ma10=0.5 WHERE signal_date=?",
            (DAY,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO index_daily (date, code, close) VALUES (?, '000300', 3800)",
            (DAY,),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO etf_daily (date, code, close, raw_close) "
            "VALUES (?, ?, ?, ?)",
            [(DAY, code, 1.0 + index * 0.1, 1.0 + index * 0.1) for index, code in enumerate(codes)],
        )
    attack_payload = {
        "trade_date": DAY,
        "live": False,
        "rows": [
            {"code": code, "attack_rank": index, "attack_score": 1.0 - index * 0.01}
            for index, code in enumerate(codes, 1)
        ],
    }
    preview = build_today_preview(
        conn,
        PreviewRequest.from_payloads(
            DAY,
            market={"trade_date": DAY, "live": False},
            attack_payload=attack_payload,
            defense_payload=_empty_payload(),
            strategy=PURE_ATTACK,
        ),
    ).to_dict()

    assert preview["status"] == "ok"
    assert preview["state"] == "attack"
    assert preview["regime"] == "bear"
    assert preview["is_rebalance"] is True
    assert preview["reason"] == "initial_buy"
    assert preview["trade_count"] == 5
    assert {row["code"] for row in preview["positions"]} == set(codes)
    assert preview["held_positions"] == []
    assert preview["held_cash_weight"] == 1.0
    conn.close()


def test_held_positions_mark_previous_holdings_to_intraday_before_rebalance() -> None:
    from types import SimpleNamespace

    from pentad.finance.allweather.engine.models import Holding, PnlRow
    from pentad.finance.allweather.runtime.preview.payload import _held_position_rows

    day = "2026-12-24"
    previous = (
        Holding("A", "ETF-A", 0.6, 10.0, "2026-12-23", "2026-12-01"),
        Holding("B", "ETF-B", 0.4, 20.0, "2026-12-23", "2026-12-01"),
    )
    pnl = (
        PnlRow(day, "A", "ETF-A", 0.6, 10.0, 10.5, 0.05, 0.03, False, "defense"),
        PnlRow(day, "B", "ETF-B", 0.4, 20.0, 19.6, -0.02, -0.008, False, "defense"),
    )
    result = SimpleNamespace(pnl=pnl, state_before="defense")
    from pentad.finance.allweather.engine.models import Quote

    quotes = {
        "A": Quote("A", 10.5, day, False),
        "B": Quote("B", 19.6, day, False),
    }
    held, cash = _held_position_rows(previous, 0.0, result, quotes, day)

    assert [row.code for row in held] == ["A", "B"]
    assert held[0].close == 10.5 and held[1].close == 19.6
    assert held[0].day_return == 0.05 and held[1].day_return == -0.02
    assert held[0].price_date == day and held[1].price_date == day
    assert held[0].entry_date == "2026-12-01" and held[1].entry_date == "2026-12-01"
    # 权重按当日收益漂移：0.6*1.05/1.022 与 0.4*0.98/1.022，而非换仓目标权重。
    assert abs(held[0].weight - 0.6 * 1.05 / 1.022) < 1e-8
    assert abs(held[1].weight - 0.4 * 0.98 / 1.022) < 1e-8
    assert abs(sum(row.weight for row in held) - 1.0) < 1e-7
    assert cash == 0.0
