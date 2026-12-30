"""今日数据兜底：从已落库排名/宏观事实派生，不读取盘中实时预览。"""

from __future__ import annotations

from datetime import datetime

from pentad.application.queries import today_rebalance
from pentad.application.queries.readers import Readers
from pentad.application.queries.records import RecordsQueries
from pentad.application.queries.today import TodaySections
from pentad.application.queries.today_overview import TodayOverviewQueries
from pentad.composition import build_readers, ensure_schemas
from pentad.core.db import get_conn
from pentad.finance.allweather_api import ALLWEATHER_RULE_VERSION, PreviewRequest
from pentad.finance.rankings import build
from pentad.finance.today_api import PREVIEW_KIND, PURE_ATTACK_PREVIEW_KIND, get_today_writer
from pentad.tests.support import readers_with

# 统一注入式读模型句柄：service 均为进程内单例、连接动态取自 app.core.db，
# 因此可在模块级装配，测试内 monkeypatch get_conn 依旧生效。
READERS: Readers = build_readers()
SECTIONS = TodaySections(READERS)
OVERVIEW = TodayOverviewQueries(READERS)
RECORDS = RecordsQueries(READERS)


def _seed(conn) -> str:
    day = "2026-01-05"
    prev = "2026-01-02"
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO etfs (code, name, status) VALUES (?, ?, 'active')",
            [("510300", "沪深300ETF"), ("511010", "国债ETF")],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO etf_daily (date, code, close, raw_close) VALUES (?, ?, ?, ?)",
            [
                (prev, "510300", 4.0, 4.0),
                (day, "510300", 4.08, 4.08),
                (prev, "511010", 100.0, 100.0),
                (day, "511010", 100.1, 100.1),
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO index_daily (date, code, close) VALUES (?, '000300', ?)",
            [(prev, 4000.0), (day, 4080.0)],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO ranking_run "
            "(strategy, signal_date, status, rows_total, universe, rule_version, generated_at) "
            "VALUES (?, ?, 'ok', ?, 2, 'test', '2026-01-05 18:30:00')",
            [("attack", day, 2), ("defense", day, 1)],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO ranking_daily "
            "(strategy, signal_date, code, score, rank, in_pool, status, rule_version, generated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, 'test', '2026-01-05 18:30:00')",
            [
                ("attack", day, "510300", 0.9, 1, "candidate"),
                ("attack", day, "511010", 0.5, 2, "candidate"),
                ("defense", day, "511010", 0.8, 1, "selected"),
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO fact_macro_breadth "
            "(signal_date, code, name, close, ma60, above, ret1) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (day, "510300", "沪深300ETF", 4.08, 3.9, 1, 0.02),
                (day, "511010", "国债ETF", 100.1, 100.0, 1, 0.001),
            ],
        )
        conn.execute(
            "INSERT OR REPLACE INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, ret1_valid, ret1_up, ret1_down, ret1_flat, "
            " median_ret1, generated_at) "
            "VALUES (?, 4080, 4000, 0, 1.0, 0.3, 0, 2, 2, 0, 0, 0.02, '2026-01-05 18:31:00')",
            (day,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO fact_macro_intraday "
            "(trade_date, ts, above, below, valid, breadth60, up, down, flat, median_pct, "
            " hs300_price, hs300_pct) VALUES (?, '2026-01-05 14:59:45', 2, 0, 2, 1.0, 2, 0, 0, 0.02, 4080, 0.02)",
            (day,),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO trade_calendar (date) VALUES (?)",
            [(prev,), (day,)],
        )
        conn.execute(
            "INSERT OR REPLACE INTO allweather_state_daily "
            "(date, state_before, state, regime, is_due, is_rebalance, reason, nav, cash_weight, "
            " rule_version, created_at) "
            "VALUES (?, 'cash', 'cash', 'bull', 0, 0, 'seed', 1.0, 1.0, 'test', '2026-01-02 18:30:00')",
            (prev,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO allweather_state_daily "
            "(date, state_before, state, regime, is_due, is_rebalance, reason, last_rebalance_date, "
            " days_since_rebalance, nav_start, nav, day_return, contribution_sum, "
            " cash_weight_start, cash_weight, positions_count, turnover, data_status, data_note, "
            " rule_version, created_at) "
            "VALUES (?, 'attack', 'attack', 'bull', 1, 1, 'attack_rotate', ?, 5, 1.0, 1.0105, "
            " 0.0105, 0.0105, 0.0, 0.0, 2, 0.1, 'ok', '', 'test', '2026-01-05 18:30:00')",
            (day, day),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO allweather_position_daily "
            "(date, code, name, sleeve, weight, close, price_date, stale, entry_date) "
            "VALUES (?, ?, ?, 'attack', ?, ?, ?, 0, ?)",
            [
                (day, "510300", "沪深300ETF", 0.5, 4.08, day, day),
                (day, "511010", "国债ETF", 0.5, 100.1, day, day),
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO allweather_pnl_daily "
            "(date, code, name, sleeve, weight_start, close_start, close_end, day_return, "
            " contribution, stale) VALUES (?, ?, ?, 'attack', ?, ?, ?, ?, ?, 0)",
            [
                (day, "510300", "沪深300ETF", 0.5, 4.0, 4.08, 0.02, 0.01),
                (day, "511010", "国债ETF", 0.5, 100.0, 100.1, 0.001, 0.0005),
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO allweather_trade_ledger "
            "(date, seq, code, name, action, prev_weight, target_weight, delta_weight, "
            " price, price_date, stale, reason) VALUES (?, ?, ?, ?, 'buy', 0.0, 0.5, 0.5, ?, ?, 0, 'attack_rotate')",
            [
                (day, 1, "510300", "沪深300ETF", 4.08, day),
                (day, 2, "511010", "国债ETF", 100.1, day),
            ],
        )
        conn.execute(
            "UPDATE allweather_state_daily SET rule_version=?",
            (ALLWEATHER_RULE_VERSION,),
        )
    return day


def test_intraday_rankings_carry_previous_ranks(monkeypatch) -> None:
    ensure_schemas()
    conn = get_conn()
    _seed(conn)
    monkeypatch.setattr(
        build,
        "build_attack_day",
        lambda *args, **kwargs: (
            [{"code": "511010", "rank": 1, "score": 0.5}],
            {"details": {"511010": {"core_factors": []}}},
        ),
    )
    monkeypatch.setattr(
        build,
        "build_defense_day",
        lambda *args, **kwargs: (
            [{"code": "511010", "rank": 1, "score": 0.8, "status": "selected"}],
            {"details": {"511010": {"code": "511010", "rank": 1, "score": 0.8, "selected": False}}},
        ),
    )

    # 上一交易日 2026-01-05 的正式排名：进攻 511010 第 2、防御第 1。
    attack, defense = build.build_intraday_rankings(conn, "2026-01-06", {})
    assert attack["prev_rank_available"] is True
    assert attack["rows"][0]["prev_rank"] == 2
    assert defense["prev_rank_available"] is True
    assert defense["rows"][0]["prev_rank"] == 1


def test_annotate_rows_marks_held_and_attack_selection() -> None:
    ranked = [f"c{i:02d}" for i in range(1, 18)]
    rows = [{"code": code, "rank": idx} for idx, code in enumerate(ranked, start=1)]
    held = {"c06": 0.5, "c16": 0.5}

    attack = {row["code"]: row for row in build.annotate_rows("attack", rows, held)}
    # 持仓在前 15 缓冲带内保留；rank16 掉出缓冲带卖出；总名额仍是 top5。
    assert attack["c06"]["held"] is True and attack["c06"]["held_weight"] == 0.5
    assert attack["c06"]["selected"] is True
    assert attack["c16"]["held"] is True and attack["c16"]["selected"] is False
    assert attack["c01"]["held"] is False and attack["c01"]["selected"] is True
    assert attack["c05"]["selected"] is False

    defense_rows = [
        {"code": "c01", "rank": 1, "selected": True, "status": "selected"},
        {"code": "c06", "rank": 2, "selected": False, "status": "candidate"},
    ]
    defense = {row["code"]: row for row in build.annotate_rows("defense", defense_rows, held)}
    assert defense["c01"]["selected"] is True and defense["c01"]["held"] is False
    assert defense["c06"]["held"] is True and defense["c06"]["selected"] is False
    assert "held" not in defense_rows[0]


def test_rankings_and_market_from_settled_facts() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)

    rankings = READERS.today.settled_rankings(conn, day)
    attack = rankings["attack"]
    defense = rankings["defense"]
    assert attack is not None and defense is not None
    assert [row["code"] for row in attack["payload"]["rows"]] == ["510300", "511010"]
    assert abs(attack["payload"]["rows"][0]["last_pct"] - 0.02) < 1e-9
    assert attack["payload"]["prev_rank_available"] is False
    assert defense["payload"]["rows"][0]["selected"] is True
    assert defense["payload"]["rows"][0]["status"] == "selected"

    market = READERS.today.settled_market(conn, day)
    assert market["trade_date"] == day
    assert market["above"] == 2 and market["valid"] == 2
    assert market["breadth60"] == 1.0
    assert market["hs300"]["pct"] is not None
    assert len(market["points"]) == 1
    assert market["live"] is False


def test_today_sections_expose_sources_and_holdings() -> None:
    ensure_schemas()
    day = _seed(get_conn())
    moment = datetime(2026, 1, 5, 10, 0)

    status = SECTIONS.status(now=moment)
    assert status["mode"] == "settled"
    assert status["official_date"] == day

    macro = SECTIONS.macro(now=moment)
    assert macro["source"] == "settled"
    assert macro["data"]["breadth60"] == 1.0
    assert macro["data"]["live"] is False

    rankings = SECTIONS.rankings(now=moment)
    assert rankings["source"] == "settled"
    assert rankings["attack"]["payload"]["rows"][0]["code"] == "510300"
    attack_row = rankings["attack"]["payload"]["rows"][0]
    assert attack_row["held"] is True and attack_row["held_weight"] == 0.5
    assert attack_row["selected"] is True
    defense_row = rankings["defense"]["payload"]["rows"][0]
    assert defense_row["held"] is True and defense_row["selected"] is True

    official = SECTIONS.official(now=moment)
    assert official["source"] == "official"
    assert len(official["data"]["positions"]) == 2


def _ensure_entry_day(conn, day: str) -> None:
    """补足交易日，使测试日落在 S6.4.0 偶数允许建仓日（相对首日期为偶数）。"""
    dates = sorted(str(row[0]) for row in conn.execute("SELECT date FROM trade_calendar"))
    if day in dates and dates.index(day) % 2 == 1:
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO trade_calendar (date) VALUES (?)",
                ("2025-12-24",),
            )


def test_allweather_preview_uses_engine_without_writing() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO trade_calendar (date) VALUES (?)",
            [
                ("2025-12-24",),
                ("2025-12-26",),
                ("2025-12-29",),
                ("2025-12-30",),
                ("2025-12-31",),
            ],
        )
    _ensure_entry_day(conn, day)
    rankings = READERS.today.settled_rankings(conn, day)
    tables = (
        "allweather_state_daily",
        "allweather_position_daily",
        "allweather_pnl_daily",
        "allweather_trade_ledger",
    )
    before = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}

    preview = READERS.allweather.preview(
        PreviewRequest.from_payloads(
            day,
            market=READERS.today.settled_market(conn, day),
            attack_payload=rankings["attack"],
            defense_payload=rankings["defense"],
        )
    ).to_dict()

    assert preview["status"] == "ok"
    assert preview["facts_mode"] == "preview"
    assert preview["date"] == day
    assert preview["state"] == "attack"
    assert preview["positions"]
    assert preview["macro_source"] == "settled"
    after = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}
    assert after == before


def test_preview_uses_supplied_quote_batch_without_market_fetch(monkeypatch) -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    _ensure_entry_day(conn, day)
    rankings = READERS.today.settled_rankings(conn, day)
    market = READERS.today.settled_market(conn, day)
    market.update(
        {
            "live": True,
            "quote_as_of": f"{day} 10:00:00",
        }
    )
    quotes = {
        "510300": {"price": 4.2, "time": f"{day} 10:00:00"},
        "511010": {"price": 101.0, "time": f"{day} 09:59:58"},
    }
    from pentad.finance.allweather.runtime.preview import facts as preview_facts

    calls: list[str] = []

    class _NoMarket:
        def quotes(self, codes, timeout: float = 5.0):
            calls.append("quotes")
            return {}

    monkeypatch.setattr(preview_facts, "get_market_reader", lambda: _NoMarket())
    preview = READERS.allweather.preview(
        PreviewRequest.from_payloads(
            day,
            market=market,
            attack_payload=rankings["attack"],
            defense_payload=rankings["defense"],
            quotes=quotes,
        )
    ).to_dict()

    assert calls == []
    assert preview["status"] == "ok"
    assert preview["price_mode"] == "intraday"
    assert preview["quote_as_of"] == f"{day} 10:00:00"


def test_preview_pnl_uses_start_of_day_holdings() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    preview_day = "2026-01-06"
    with conn:
        conn.execute("INSERT OR IGNORE INTO trade_calendar (date) VALUES (?)", (preview_day,))
    rankings = READERS.today.settled_rankings(conn, day)
    market = READERS.today.settled_market(conn, preview_day)
    before = conn.execute("SELECT COUNT(*) FROM allweather_position_daily").fetchone()[0]

    preview = READERS.allweather.preview(
        PreviewRequest.from_payloads(
            preview_day,
            market=market,
            attack_payload=rankings["attack"],
            defense_payload=rankings["defense"],
        )
    ).to_dict()

    assert preview["pnl"]
    assert {row["code"] for row in preview["pnl"]} == {"510300", "511010"}
    assert abs(sum(row["contribution"] for row in preview["pnl"]) - preview["contribution_sum"]) < 1e-9
    assert preview["cash_weight_start"] == 0.0
    assert preview["price_mode"] == "carried_close"
    assert all(row["stale"] for row in preview["pnl"])
    after = conn.execute("SELECT COUNT(*) FROM allweather_position_daily").fetchone()[0]
    assert after == before


def test_today_official_contract_uses_pnl_and_latest_date() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)

    section = SECTIONS.official(now=datetime(2026, 1, 5, 10, 0))
    official = section["data"]

    assert section["source"] == "official"
    assert official["date"] == day
    assert official["is_rebalance"] is True
    assert official["is_due"] is True
    assert len(official["pnl"]) == 2
    assert len(official["positions"]) == 2
    assert len(official["trades"]) == 2
    assert abs(sum(row["contribution"] for row in official["pnl"]) - official["day_return"]) < 1e-9
    assert official["reason_text"] == "进攻组合定期轮动"
    assert official["positions"][0]["stale"] is False
    assert official["trades"][0]["stale"] is False


def test_today_sections_expose_next_rebalance(monkeypatch) -> None:
    ensure_schemas()
    _seed(get_conn())
    dates = [
        "2015-01-05",
        "2025-12-26",
        "2025-12-29",
        "2025-12-30",
        "2025-12-31",
        "2026-01-02",
        "2026-01-05",
        "2026-01-06",
        "2026-01-07",
        "2026-01-08",
        "2026-01-09",
    ]

    class _Calendar:
        def all_dates(self) -> list[str]:
            return dates

        def is_trading_day(self, day: str) -> bool:
            return day in dates

        def last_trading_day(self, on_or_before: str) -> str | None:
            earlier = [day for day in dates if day <= on_or_before]
            return earlier[-1] if earlier else None

    calendar_api = _Calendar()
    overview_q = TodayOverviewQueries(readers_with(calendar=calendar_api))

    overview = overview_q.overview(now=datetime(2026, 1, 5, 20, 0))
    assert overview["strategy"]["mode"] == "official"
    assert overview["calendar"]["is_rebalance_day"] is False
    assert overview["calendar"]["next_rebalance_date"] == "2026-01-09"
    assert overview["calendar"]["trading_days_to_rebalance"] == 4

    node = overview_q.overview(now=datetime(2026, 1, 9, 10, 0))["calendar"]
    assert node["is_rebalance_day"] is True

    sunday = overview_q.overview(now=datetime(2026, 1, 4, 10, 0))["calendar"]
    assert sunday["is_rebalance_day"] is False
    assert sunday["next_rebalance_date"] == "2026-01-09"
    assert sunday["trading_days_to_rebalance"] is None


def test_today_strategy_without_snapshot_falls_back_to_official() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    next_day = "2026-01-06"
    with conn:
        conn.execute("INSERT OR REPLACE INTO trade_calendar (date) VALUES (?)", (next_day,))

    moment = datetime(2026, 1, 6, 10, 0)
    status = SECTIONS.status(now=moment)
    assert status["mode"] == "carried"
    assert status["official_date"] == day

    strategy = SECTIONS.strategy(now=moment)
    assert strategy["mode"] == "official"
    assert strategy["preview"] is None
    assert SECTIONS.official(now=moment)["data"]["date"] == day


def test_today_strategy_reads_materialized_preview(monkeypatch) -> None:
    ensure_schemas()
    conn = get_conn()
    _seed(conn)
    day = "2026-01-06"
    with conn:
        conn.execute("INSERT OR REPLACE INTO trade_calendar (date) VALUES (?)", (day,))
    payload = {
        "facts_mode": "preview",
        "date": day,
        "generated_at": "2026-01-06 10:00:15",
        "nav": 123.0,
    }
    get_today_writer().save_snapshot(conn, PREVIEW_KIND, day, "2026-01-06 10:00:15", payload)

    api = READERS.allweather

    def _unexpected(*args, **kwargs):
        raise AssertionError("strategy should read the materialized preview")

    monkeypatch.setattr(api, "preview", _unexpected)
    strategy = SECTIONS.strategy(now=datetime(2026, 1, 6, 10, 0, 30))

    assert strategy["mode"] == "preview"
    assert strategy["source"] == "preview"
    assert strategy["as_of"] == "2026-01-06 10:00:15"
    assert strategy["preview"] == payload


def test_today_strategy_does_not_compute_preview_without_snapshot(monkeypatch) -> None:
    ensure_schemas()
    conn = get_conn()
    _seed(conn)
    next_day = "2026-01-07"
    with conn:
        conn.execute("INSERT OR REPLACE INTO trade_calendar (date) VALUES (?)", (next_day,))

    api = READERS.allweather

    def _unexpected(*args, **kwargs):
        raise AssertionError("strategy must not compute preview on the read path")

    monkeypatch.setattr(api, "preview", _unexpected)
    first = SECTIONS.strategy(now=datetime(2026, 1, 7, 10, 0))
    second = SECTIONS.strategy(now=datetime(2026, 1, 7, 10, 0, 5))

    assert first["mode"] == "official"
    assert first["preview"] is None
    assert second["mode"] == "official"
    assert second["preview"] is None


def test_today_macro_uses_intraday_before_settlement() -> None:
    ensure_schemas()
    conn = get_conn()
    _seed(conn)
    day = "2026-01-08"
    with conn:
        conn.execute("INSERT OR REPLACE INTO trade_calendar (date) VALUES (?)", (day,))
        conn.execute(
            "INSERT OR REPLACE INTO fact_macro_intraday "
            "(trade_date, ts, above, below, valid, breadth60, up, down, flat, median_pct, "
            " hs300_price, hs300_pct) VALUES (?, ?, 1, 1, 2, 0.5, 1, 1, 0, 0.0, 4000, 0.0)",
            (day, f"{day} 10:00:00"),
        )

    moment = datetime(2026, 1, 8, 10, 0)
    status = SECTIONS.status(now=moment)
    assert status["mode"] == "intraday"

    macro = SECTIONS.macro(now=moment)
    assert macro["source"] == "intraday"
    assert macro["data"]["breadth60"] == 0.5


def test_today_segment_on_rebalance_day_uses_previous_segment() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    prev = "2026-01-02"
    with conn:
        conn.execute(
            "UPDATE allweather_state_daily SET is_rebalance=1, nav=1.0 WHERE date=?",
            (prev,),
        )
        conn.execute(
            "UPDATE allweather_state_daily SET is_rebalance=1, nav=1.0105, "
            "closed_segment_return=0.0105, segment_return=0 WHERE date=?",
            (day,),
        )

    segment = SECTIONS.segment(now=datetime(2026, 1, 5, 20, 0))

    assert segment["mode"] == "closed"
    assert segment["start_date"] == prev
    assert segment["end_date"] == day
    assert segment["trading_days"] == 1
    assert abs(segment["portfolio_return"] - 0.0105) < 1e-9
    assert abs(segment["portfolio_nav_start"] - 1.0) < 1e-9
    assert abs(segment["by_code"]["510300"]["return"] - 0.02) < 1e-9
    assert abs(segment["by_code"]["511010"]["return"] - 0.001) < 1e-9


def test_today_segment_current_mode_uses_last_rebalance() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    prev = "2026-01-02"
    next_day = "2026-01-06"
    with conn:
        conn.execute(
            "UPDATE allweather_state_daily SET is_rebalance=1, nav=1.0 WHERE date=?",
            (prev,),
        )
        conn.execute(
            "UPDATE allweather_state_daily SET is_rebalance=0, nav=1.02, "
            "segment_start_date=?, segment_start_nav=1.0, segment_return=0.02 WHERE date=?",
            (prev, day),
        )
        conn.execute("INSERT OR REPLACE INTO trade_calendar (date) VALUES (?)", (next_day,))
        conn.executemany(
            "INSERT OR REPLACE INTO etf_daily (date, code, close, raw_close) VALUES (?, ?, ?, ?)",
            [
                (next_day, "510300", 4.12, 4.12),
                (next_day, "511010", 100.2, 100.2),
            ],
        )
        conn.execute(
            "INSERT OR REPLACE INTO allweather_state_daily "
            "(date, state_before, state, regime, is_due, is_rebalance, reason, nav, cash_weight, "
            " segment_start_date, segment_start_nav, segment_return, rule_version, created_at) "
            "VALUES (?, 'attack', 'attack', 'bull', 0, 0, 'seed', 1.02, 0.0, ?, 1.0, 0.02, "
            " 'test', '2026-01-06 18:30:00')",
            (next_day, prev),
        )

    segment = SECTIONS.segment(now=datetime(2026, 1, 6, 20, 0))

    assert segment["mode"] == "current"
    assert segment["start_date"] == prev
    assert segment["end_date"] == next_day
    assert segment["trading_days"] == 2
    assert abs(segment["portfolio_return"] - 0.02) < 1e-9
    assert abs(segment["by_code"]["510300"]["return"] - 0.03) < 1e-9
    assert abs(segment["by_code"]["511010"]["return"] - 0.002) < 1e-9


def test_today_overview_and_context_shapes() -> None:
    ensure_schemas()
    day = _seed(get_conn())
    moment = datetime(2026, 1, 5, 10, 0)

    overview = OVERVIEW.overview(now=moment)
    assert set(overview) == {
        "status",
        "calendar",
        "macro",
        "strategy",
        "official",
        "rebalance",
        "pure_attack",
        "pure_defense",
        "attack_cash",
    }
    assert overview["official"]["data"]["date"] == day
    assert overview["strategy"]["mode"] == "official"
    assert overview["strategy"]["preview"] is None
    assert "is_rebalance_day" not in overview["rebalance"]
    assert "server_now" not in overview["rebalance"]
    for peer in ("pure_attack", "pure_defense", "attack_cash"):
        assert set(overview[peer]) == {"strategy", "official", "rebalance"}
        assert overview[peer]["strategy"]["mode"] == "official"
        assert set(overview[peer]["official"]) == {"source", "as_of", "data"}
        assert "is_rebalance_day" not in overview[peer]["rebalance"]

    context = OVERVIEW.context(now=moment)
    assert set(context) == {"rankings", "segment", "pure_attack", "pure_defense", "attack_cash"}
    assert "is_rebalance_day" not in context["rankings"]
    assert context["segment"]["latest_day_was_rebalance"] is True
    assert "is_rebalance_day" not in context["segment"]
    for peer in ("pure_attack", "pure_defense", "attack_cash"):
        assert set(context[peer]) == {"segment"}
        assert "mode" in context[peer]["segment"]


def test_records_overview_returns_nav_and_hs300_series() -> None:
    ensure_schemas()
    conn = get_conn()
    _seed(conn)
    with conn:
        conn.execute(
            "UPDATE allweather_state_daily SET macro_date='2026-01-02', breadth60=1.0, "
            " breadth_threshold=0.3, hs300_close=4000, hs300_ma250=3900, "
            " hs300_below_ma250=0, risk_condition=0 WHERE date='2026-01-02'"
        )
        conn.execute(
            "UPDATE allweather_state_daily SET macro_date='2026-01-05', breadth60=1.0, "
            " breadth_threshold=0.3, hs300_close=4080, hs300_ma250=3900, "
            " hs300_below_ma250=0, risk_condition=0 WHERE date='2026-01-05'"
        )

    data = RECORDS.overview("2026-01-02", "2026-01-05")

    assert data["count"] == 2
    assert data["start"] == "2026-01-02"
    assert data["end"] == "2026-01-05"
    assert abs(data["start_nav"] - 1.0) < 1e-9
    assert data["rows"][1]["is_rebalance"] is True
    assert data["rows"][1]["reason_text"] == "进攻组合定期轮动"
    assert abs(data["rows"][1]["hs300_nav"] - 1.02) < 1e-9
    assert data["rows"][1]["drawdown"] is not None
    assert {row["code"] for row in data["rows"][1]["pnl"]} == {"510300", "511010"}
    assert abs(sum(row["contribution"] for row in data["rows"][1]["pnl"]) - 0.0105) < 1e-9
    assert data["meta"]["latest_date"] == "2026-01-05"
    assert data["meta"]["rule_version"] == ALLWEATHER_RULE_VERSION
    assert data["meta"]["qfq_revision"] is None
    assert data["meta"]["history_revision"]


def _seed_pure_attack_rows(conn, day: str) -> None:
    prev = "2026-01-02"
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO strategy_state_daily "
            "(strategy, date, state_before, state, regime, is_due, is_rebalance, reason, "
            " last_rebalance_date, days_since_rebalance, nav_start, nav, day_return, "
            " contribution_sum, cash_weight_start, cash_weight, overlay_exposure_start, "
            " overlay_exposure, positions_count, turnover, segment_start_date, segment_start_nav, "
            " segment_return, closed_segment_return, data_status, data_note, rule_version, created_at) "
            "VALUES ('pure_attack', ?, 'attack', 'attack', 'bull', 1, 1, 'attack_rotate', ?, 0, "
            " 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 2, 0.5, ?, 1.0, 0.0, NULL, 'ok', '', ?, ?)",
            (prev, prev, prev, ALLWEATHER_RULE_VERSION, f"{prev} 18:30:00"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO strategy_state_daily "
            "(strategy, date, state_before, state, regime, is_due, is_rebalance, reason, "
            " last_rebalance_date, days_since_rebalance, nav_start, nav, day_return, "
            " contribution_sum, cash_weight_start, cash_weight, overlay_exposure_start, "
            " overlay_exposure, positions_count, turnover, segment_start_date, segment_start_nav, "
            " segment_return, closed_segment_return, data_status, data_note, rule_version, created_at) "
            "VALUES ('pure_attack', ?, 'attack', 'attack', 'bear', 1, 1, 'attack_rotate', ?, 5, "
            " 1.0, 1.0105, 0.0105, 0.0105, 0.0, 0.0, 1.0, 1.0, 2, 0.1, ?, 1.0, 0.0, 0.0105, "
            " 'ok', '', ?, ?)",
            (day, day, prev, ALLWEATHER_RULE_VERSION, f"{day} 18:30:00"),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO strategy_position_daily "
            "(strategy, date, code, name, sleeve, weight, close, price_date, stale, entry_date) "
            "VALUES ('pure_attack', ?, ?, ?, 'attack', ?, ?, ?, 0, ?)",
            [
                (day, "510300", "沪深300ETF", 0.5, 4.08, day, day),
                (day, "511010", "国债ETF", 0.5, 100.1, day, day),
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO strategy_pnl_daily "
            "(strategy, date, code, name, sleeve, weight_start, close_start, close_end, "
            " day_return, contribution, stale) "
            "VALUES ('pure_attack', ?, ?, ?, 'attack', 0.5, ?, ?, ?, ?, 0)",
            [
                (day, "510300", "沪深300ETF", 4.0, 4.08, 0.02, 0.01),
                (day, "511010", "国债ETF", 100.0, 100.1, 0.001, 0.0005),
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO strategy_trade_ledger "
            "(strategy, date, seq, code, name, action, prev_weight, target_weight, "
            " delta_weight, price, price_date, stale, reason) "
            "VALUES ('pure_attack', ?, ?, ?, ?, 'buy', 0.0, 0.5, 0.5, ?, ?, 0, 'attack_rotate')",
            [
                (day, 1, "510300", "沪深300ETF", 4.08, day),
                (day, 2, "511010", "国债ETF", 100.1, day),
            ],
        )


def test_today_pure_attack_sections_use_strategy_tables() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    _seed_pure_attack_rows(conn, day)
    with conn:
        conn.execute(
            "UPDATE allweather_state_daily SET is_rebalance=1 WHERE date='2026-01-02'"
        )
        conn.execute(
            "UPDATE allweather_state_daily SET is_rebalance=1, "
            "closed_segment_return=0.0105 WHERE date=?",
            (day,),
        )
    moment = datetime(2026, 1, 5, 20, 0)

    section = SECTIONS.pure_attack_official(now=moment)
    official = section["data"]
    assert section["source"] == "official"
    assert official["date"] == day
    assert official["state"] == "attack"
    assert official["regime"] == "bear"
    assert len(official["positions"]) == 2
    assert len(official["trades"]) == 2
    assert abs(sum(row["contribution"] for row in official["pnl"]) - official["day_return"]) < 1e-9

    rebalance = today_rebalance.pure_attack_rebalance(READERS, now=moment)
    assert rebalance["source"] == "official"
    assert rebalance["data"]["mode"] == "official_today"
    assert rebalance["data"]["date"] == day
    assert rebalance["data"]["trade_count"] == 2

    segment = SECTIONS.pure_attack_segment(now=moment)
    assert segment["mode"] == "closed"
    assert segment["start_date"] == "2026-01-02"
    assert segment["end_date"] == day
    assert abs(segment["portfolio_return"] - 0.0105) < 1e-9
    assert abs(segment["by_code"]["510300"]["return"] - 0.02) < 1e-9
    # 全天候自己的区间统计不被纯进攻策略覆盖。
    allweather_segment = SECTIONS.segment(now=moment)
    assert allweather_segment["start_date"] == "2026-01-02"
    assert abs(allweather_segment["portfolio_return"] - 0.0105) < 1e-9

    overview = OVERVIEW.overview(now=moment)
    assert overview["pure_attack"]["official"]["data"]["date"] == day
    assert overview["pure_attack"]["rebalance"]["data"]["mode"] == "official_today"


def test_today_pure_attack_preview_reads_its_own_snapshot() -> None:
    ensure_schemas()
    conn = get_conn()
    day = _seed(conn)
    _seed_pure_attack_rows(conn, day)
    next_day = "2030-01-07"
    with conn:
        conn.execute("INSERT OR REPLACE INTO trade_calendar (date) VALUES (?)", (next_day,))
    payload = {
        "facts_mode": "preview",
        "date": next_day,
        "is_rebalance": True,
        "is_due": True,
        "reason": "attack_rotate",
        "reason_text": "进攻组合定期换仓",
        "state_before": "attack",
        "state": "attack",
        "regime": "bear",
        "nav": 1.02,
        "trades": [
            {
                "seq": 1,
                "code": "510300",
                "name": "沪深300ETF",
                "action": "buy",
                "prev_weight": 0.0,
                "target_weight": 1.0,
                "delta_weight": 1.0,
                "price": 4.1,
                "price_date": next_day,
                "stale": False,
                "reason": "attack_rotate",
                "reason_text": "进攻组合定期换仓",
                "day_return": 0.0,
            }
        ],
        "positions": [
            {
                "code": "510300",
                "name": "沪深300ETF",
                "sleeve": "attack",
                "weight": 1.0,
                "close": 4.1,
                "price_date": next_day,
                "entry_date": next_day,
                "stale": False,
                "day_return": 0.0,
            }
        ],
        "pnl": [],
        "warnings": [],
        "generated_at": f"{next_day} 10:00:15",
    }
    get_today_writer().save_snapshot(
        conn,
        PURE_ATTACK_PREVIEW_KIND,
        next_day,
        f"{next_day} 10:00:15",
        payload,
    )
    moment = datetime(2030, 1, 7, 10, 0, 30)

    strategy = SECTIONS.pure_attack_strategy(now=moment)
    assert strategy["mode"] == "preview"
    assert strategy["source"] == "preview"
    assert strategy["as_of"] == f"{next_day} 10:00:15"
    assert strategy["preview"] == payload
    # 只有纯进攻快照，不应污染全天候的正式回退。
    assert SECTIONS.strategy(now=moment)["mode"] == "official"

    rebalance = today_rebalance.pure_attack_rebalance(READERS, now=moment)
    assert rebalance["source"] == "preview"
    assert rebalance["data"]["mode"] == "simulated_today"
    assert rebalance["data"]["is_today"] is True
    assert rebalance["data"]["trade_count"] == 1
