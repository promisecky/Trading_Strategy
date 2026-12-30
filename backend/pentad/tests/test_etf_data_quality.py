"""ETF 原始数据变化日志、自检与派生修复链路测试。"""

from __future__ import annotations

import sqlite3

from pentad.application.commands.repair import RepairDerivedData
from pentad.application.commands.settlement import SettleTradingDay
from pentad.composition import ensure_schemas
from pentad.finance.allweather.data import theme_flow
from pentad.finance.marketdata.repositories import daily as daily_repo
from pentad.finance.marketdata.repositories import shares as shares_repo
from pentad.finance.quality import inspection as quality


def _memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    return conn


def test_theme_share_growth_normalizes_share_split() -> None:
    conn = _memory_conn()
    codes = [f"80000{i}" for i in range(12)]
    dates = [f"2025-01-{day:02d}" for day in range(1, 31)]
    with conn:
        conn.executemany(
            "INSERT INTO etfs(code, name, fund_type, status) VALUES (?, ?, '指数型-股票', 'active')",
            [(code, f"半导体ETF测试{code}") for code in codes],
        )
        conn.executemany(
            "INSERT INTO etf_category(code, category, industry, board) "
            "VALUES (?, 'industry_theme', 'semiconductor', NULL)",
            [(code,) for code in codes],
        )
        conn.execute(
            "INSERT INTO app_meta(key, value, updated_at) VALUES ('etf_category_revision', 'r1', '2025-01-01 00:00:00')"
        )
        conn.execute("INSERT INTO trade_calendar(date) VALUES " + ",".join(f"('{day}')" for day in dates))
        for index, day in enumerate(dates):
            for code in codes:
                raw_shares = 100.0 * (2.0 if code == codes[0] and index >= 24 else 1.0)
                raw_price = 1.0 * (0.5 if code == codes[0] and index >= 24 else 1.0)
                conn.execute(
                    "INSERT INTO etf_shares(date, code, shares_yi) VALUES (?, ?, ?)",
                    (day, code, raw_shares),
                )
                conn.execute(
                    "INSERT INTO etf_daily(date, code, close, raw_close) VALUES (?, ?, ?, ?)",
                    (day, code, raw_price, raw_price),
                )
        conn.execute(
            "INSERT INTO etf_share_scale(code, date, ratio, method, detected_at) "
            "VALUES (?, ?, 2.0, 'split', '2025-01-25 00:00:00')",
            (codes[0], dates[24]),
        )
    values = theme_flow.build_theme_share_growth_series(conn, dates)
    # 拆分前后真实规模不变，因此拆分归一后窗口跨过拆分日的增长率应为 0。
    assert values[dates[25]] is not None
    assert abs(values[dates[25]]) < 1e-9
    conn.close()


def test_share_scale_upsert_bumps_revision_and_logs_change(monkeypatch) -> None:
    conn = _memory_conn()
    monkeypatch.setattr(shares_repo, "get_conn", lambda: conn)
    event = {"code": "510310", "date": "2024-09-20", "ratio": 0.5116, "method": "split"}
    first_rev = shares_repo.share_scale_revision(conn)
    shares_repo.upsert_scales([event])
    second_rev = shares_repo.share_scale_revision(conn)
    assert second_rev and second_rev != first_rev
    # 幂等重复写入不产生新修订/新日志
    shares_repo.upsert_scales([event])
    assert shares_repo.share_scale_revision(conn) == second_rev
    rows = conn.execute("SELECT source, code, repair_from FROM etf_data_change").fetchall()
    assert [(r["source"], r["code"], r["repair_from"]) for r in rows] == [("share_scale", "510310", "2024-09-20")]
    shares_repo.upsert_scales([{**event, "method": "flow"}])
    assert shares_repo.share_scale_revision(conn) != second_rev
    assert conn.execute("SELECT COUNT(*) FROM etf_data_change").fetchone()[0] == 2
    conn.close()


def test_daily_upsert_logs_historical_change_only_for_older_rows(monkeypatch) -> None:
    conn = _memory_conn()
    monkeypatch.setattr(daily_repo, "get_conn", lambda: conn)
    with conn:
        conn.execute(
            "INSERT INTO etfs(code, name, fund_type, status) VALUES ('510300', '沪深300ETF', '指数型-股票', 'active')"
        )
        conn.executemany(
            "INSERT INTO etf_daily(date, code, open, close, high, low, volume, raw_close) "
            "VALUES (?, '510300', 1.0, ?, 1.0, 1.0, 100, 1.0)",
            [("2026-01-02", 1.0), ("2026-01-05", 1.0)],
        )
    daily_repo.upsert_rows(
        "510300",
        [{"date": "2026-01-05", "open": 1.0, "close": 1.05, "high": 1.05, "low": 1.0, "volume": 100, "raw_close": 1.0}],
    )
    assert conn.execute("SELECT COUNT(*) FROM etf_data_change").fetchone()[0] == 0
    daily_repo.upsert_rows(
        "510300",
        [{"date": "2026-01-02", "open": 1.0, "close": 1.1, "high": 1.1, "low": 1.0, "volume": 100, "raw_close": 1.0}],
    )
    row = conn.execute("SELECT source, code, repair_from FROM etf_data_change").fetchone()
    assert (row["source"], row["code"], row["repair_from"]) == ("raw_data", "510300", "2026-01-02")
    conn.close()


def test_quality_self_check_and_repair_plan(monkeypatch) -> None:
    conn = _memory_conn()
    with conn:
        conn.execute(
            "INSERT INTO etfs(code, name, fund_type, status) VALUES ('510300', '沪深300ETF', '指数型-股票', 'active')"
        )
        conn.execute(
            "INSERT INTO etfs(code, name, fund_type, status) "
            "VALUES ('510310', '沪深300ETF易方达', '指数型-股票', 'active')"
        )
        conn.execute(
            "INSERT INTO etf_shares(date, code, shares_yi) VALUES ('2026-01-05','510300',1.0),"
            "('2026-01-06','510300',2.0)"
        )
        conn.execute(
            "INSERT INTO etf_daily(date, code, open, close, high, low, volume, raw_close) VALUES "
            "('2026-01-05','510300',1.0,1.0,1.0,1.0,100,1.0),"
            "('2026-01-06','510300',1.1,1.1,1.1,1.1,100,1.1)"
        )
        conn.execute("INSERT INTO etf_daily(date, code, close, raw_close) VALUES ('2026-01-06','510310',-1.0,-1.0)")
        conn.execute(
            "INSERT INTO etf_adjust_event(code, ex_date, kind, factor, offset, source, detected_at) "
            "VALUES ('510310','2026-01-06','cash_dividend',1.0,-0.1,'overlap_audit','2026-01-06 22:00:00')"
        )
        conn.execute(
            "INSERT INTO ranking_run(strategy, signal_date, status, rows_total, rule_version, qfq_revision, "
            "generated_at) VALUES ('attack','2026-01-06','ok',1,'core8-t1-v8','old-qfq','2026-01-06 22:00:00')"
        )
        conn.execute(
            "INSERT INTO allweather_state_daily(date, state_before, state, reason, nav, rule_version, "
            "qfq_revision, created_at) "
            "VALUES ('2026-01-06','attack','attack','attack_hold',1.0,'allweather-v6','old-qfq','2026-01-06 22:00:00')"
        )
        conn.execute(
            "INSERT INTO fact_macro_daily(signal_date, breadth_threshold, risk_condition, hs300_below_ma250, "
            "theme_share_growth20) VALUES ('2026-01-05',0.3,0,0,0.5)"
        )
    conn.execute("INSERT INTO trade_calendar(date) VALUES ('2026-01-05'),('2026-01-06')")
    monkeypatch.setattr(
        "pentad.finance.allweather.data.theme_flow.build_theme_share_growth_series",
        lambda connection, calendar: {"2026-01-05": 0.1},
    )
    monkeypatch.setattr(
        "pentad.finance.quality.changes._meta_get", lambda connection, key: "new-qfq" if key == "qfq_revision" else None
    )
    report = quality.run_self_check(conn, limit=5)
    by_key = {issue.key: issue for issue in report.issues}
    assert by_key["raw_price_integrity"].severity == "warning"
    assert by_key["adjustment_coverage"].severity == "warning"
    assert by_key["share_scale_coverage"].severity == "warning"
    assert by_key["theme_share_growth"].severity == "warning"
    assert by_key["derived_revisions"].severity == "warning"
    plan = quality.suggest_repair_plan(report)
    assert plan["required"] is True
    assert plan["start"] == "2026-01-05"
    assert plan["rebuild_rankings"] is True
    conn.close()


class _Calendar:
    def __init__(self, days: list[str]) -> None:
        self._days = days

    def trading_days(self, start=None, end=None):
        return [day for day in self._days if (start is None or day >= start) and (end is None or day <= end)]

    def last_trading_day(self, on_or_before: str):
        days = [day for day in self._days if day <= on_or_before]
        return days[-1] if days else None


class _Market:
    def __init__(self, calls: list[tuple], changes: list[dict]) -> None:
        self.calls = calls
        self.changes = changes

    def pending_data_changes(self):
        return [item for item in self.changes if item["status"] == "pending"]

    def mark_data_changes_repaired(self, ids, repaired_until):
        self.calls.append(("market.mark_repaired", tuple(ids), repaired_until))
        for item in self.changes:
            if item["id"] in ids:
                item["status"] = "repaired"
        return len(ids)

    def sync_derived_revisions(self, repaired_until):
        self.calls.append(("market.sync_derived_revisions", repaired_until))
        return {}

    def data_repair_plan(self):
        return {"required": False}


class _Macro:
    def __init__(self, calls):
        self.calls = calls

    def rebuild(self, start, end=None):
        self.calls.append(("macro.rebuild", start, end))
        return {"rows": 1}

    def rebuild_breadth(self, day):
        self.calls.append(("macro.rebuild_breadth", day))
        return {"rows": 1}


class _Rankings:
    def __init__(self, calls):
        self.calls = calls

    def build_day(self, day):
        self.calls.append(("rankings.build_day", day))
        return {"attack": 1, "defense": 1}


class _AllWeather:
    def __init__(self, calls):
        self.calls = calls

    def run(self, start, end=None, reset=False):
        self.calls.append(("allweather.run", start, end, reset))
        return {"days": 2}


class _Repair:
    def __init__(self, result):
        self.result = result

    def refresh_pending(self, **kwargs):
        return self.result


def test_repair_derived_data_consumes_pending_changes() -> None:
    ensure_schemas()
    calls: list[tuple] = []
    changes = [{"id": 1, "source": "price_adjust", "repair_from": "2026-12-01", "status": "pending"}]
    market = _Market(calls, changes)
    calendar = _Calendar(["2026-12-01", "2026-12-02", "2026-12-03"])
    repair = RepairDerivedData(calendar, market, market, _Macro(calls), _Rankings(calls), _AllWeather(calls))
    result = repair.refresh_pending(end="2026-12-03")
    assert result["skipped"] is False
    assert result["start"] == "2026-12-01" and result["end"] == "2026-12-03"
    assert result["pending"] == {"total": 1, "repaired": 1, "from": "2026-12-01", "to": "2026-12-03"}
    assert calls == [
        ("macro.rebuild", "2026-12-01", "2026-12-03"),
        ("macro.rebuild_breadth", "2026-12-03"),
        ("rankings.build_day", "2026-12-01"),
        ("rankings.build_day", "2026-12-02"),
        ("rankings.build_day", "2026-12-03"),
        ("allweather.run", "2026-12-01", "2026-12-03", True),
        ("market.sync_derived_revisions", "2026-12-03"),
        ("market.mark_repaired", (1,), "2026-12-03"),
    ]


def test_settlement_uses_repair_instead_of_day_only_when_history_changed() -> None:
    class Calendar:
        def is_trading_day(self, day):
            return True

    class Market:
        def final_bar_ready(self, now=None):
            return True

        def active_codes(self):
            return ["510300"]

        def ensure_daily(self, day, codes=None):
            return {"etfs": 1, "rows": 1, "blocked": False}

        def ensure_index(self, day):
            return {"indices": 1}

        def audit_adjustments(self):
            return {"codes": 1}

    class Macro:
        def __init__(self):
            self.called = False

        def rebuild(self, *args):
            self.called = True
            return {}

    class Rankings:
        def __init__(self):
            self.called = False

        def build_day(self, day):
            self.called = True
            return {}

    class AllWeather:
        def __init__(self):
            self.called = False

        def run_day_if_stale(self, day):
            self.called = True
            return {}

    macro, rankings, allweather = Macro(), Rankings(), AllWeather()
    use_case = SettleTradingDay(
        Calendar(),
        Market(),
        Market(),
        macro,
        rankings,
        allweather,
        repair=_Repair({"skipped": False, "start": "2026-12-01", "end": "2024-12-14", "steps": []}),
    )
    result = use_case.run("2026-12-14")
    assert [step["name"] for step in result["steps"]] == [
        "ETF 日线终值",
        "指数日线",
        "复权审计",
        "历史变化修复",
    ]
    assert macro.called is False and rankings.called is False and allweather.called is False
