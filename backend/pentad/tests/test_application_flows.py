"""应用用例顺序：盘后确认与全量重建。"""

from __future__ import annotations

from datetime import datetime

from pentad.application.commands.rebuild import RebuildAllData, RebuildRequest
from pentad.application.commands.settlement import SettleTradingDay
from pentad.composition import ensure_schemas
from pentad.core.db import get_conn


class _Calendar:
    def __init__(self, calls: list[tuple]) -> None:
        self.calls = calls

    def is_trading_day(self, day: str) -> bool:
        return True

    def last_trading_day(self, day: str) -> str | None:
        return "2026-12-11"

    def trading_days(self, start: str | None = None, end: str | None = None) -> list[str]:
        return ["2026-12-01", "2026-12-02"]

    def refresh(self, force: bool = False):
        self.calls.append(("calendar.refresh", force))
        return {"days": 1}


class _Market:
    def __init__(self, calls: list[tuple], final_ready: bool = True) -> None:
        self.calls = calls
        self.final_ready = final_ready

    def final_bar_ready(self, now=None) -> bool:
        return self.final_ready

    def active_codes(self) -> list[str]:
        return ["510300"]

    def ensure_daily(self, day: str, codes=None):
        self.calls.append(("market.ensure_daily", day, tuple(codes or ())))
        return {"etfs": 1, "rows": 1, "blocked": False}

    def ensure_index(self, day: str):
        self.calls.append(("market.ensure_index", day))
        return {"indices": 1}

    def audit_adjustments(self):
        self.calls.append(("market.audit_adjustments",))
        return {"codes": 1}

    def refresh_universe(self):
        self.calls.append(("market.refresh_universe",))
        return {"etfs": 1}

    def backfill_daily_full(self):
        self.calls.append(("market.backfill_daily_full",))
        return {"etfs": 1}

    def backfill_daily_incremental(self, cutoff: str):
        self.calls.append(("market.backfill_daily_incremental", cutoff))
        return {"etfs": 1}

    def backfill_index(self):
        self.calls.append(("market.backfill_index",))
        return {"indices": 1}

    def backfill_shares_range(self, end: str, recent_days: int = 0):
        self.calls.append(("market.backfill_shares_range", end))
        return {"days": 1}

    def detect_share_conversions(self):
        self.calls.append(("market.detect_share_conversions",))
        return {"codes": 1}

    def sync_static_etf_categories(self):
        self.calls.append(("market.sync_static_etf_categories",))
        return {"bootstrapped": 0}


class _Seed:
    def __init__(self, calls: list[tuple], cutoff: str) -> None:
        self.calls = calls
        self.cutoff = cutoff

    def restore(self, conn, on_rows=None):
        self.calls.append(("seed.restore", self.cutoff))
        return {"cutoff": self.cutoff, "tables": {"etf_daily": 1}, "rows": 1}


class _Macro:
    def __init__(self, calls: list[tuple]) -> None:
        self.calls = calls

    def rebuild(self, start: str, end: str | None = None):
        self.calls.append(("macro.rebuild", start, end))
        return {"rows": 1}

    def rebuild_breadth(self, day: str):
        self.calls.append(("macro.rebuild_breadth", day))
        return {"rows": 1}

    def backfill_up_ratio_ma10(self):
        self.calls.append(("macro.backfill_up_ratio_ma10",))
        return {"rows": 1}


class _Rankings:
    def __init__(self, calls: list[tuple]) -> None:
        self.calls = calls

    def build_day(self, day: str):
        self.calls.append(("rankings.build_day", day))
        return {"attack": 1, "defense": 1}


class _AllWeather:
    def __init__(self, calls: list[tuple]) -> None:
        self.calls = calls

    def run_day_if_stale(self, day: str):
        self.calls.append(("allweather.run_day_if_stale", day))
        return {"date": day}

    def run(self, start: str, end: str | None = None, reset: bool = False):
        self.calls.append(("allweather.run", start, end, reset))
        return {"days": 2}


def _clear_derived() -> None:
    conn = get_conn()
    with conn:
        for table in (
            "fact_macro_daily",
            "ranking_run",
            "ranking_daily",
            "ranking_detail_daily",
            "allweather_state_daily",
            "allweather_position_daily",
            "allweather_pnl_daily",
            "allweather_trade_ledger",
        ):
            conn.execute(f"DELETE FROM {table}")


def _services(calls: list[tuple], final_ready: bool = True):
    calendar = _Calendar(calls)
    market = _Market(calls, final_ready=final_ready)
    macro = _Macro(calls)
    rankings = _Rankings(calls)
    allweather = _AllWeather(calls)
    return calendar, market, macro, rankings, allweather


def test_settle_trading_day_order():
    ensure_schemas()
    calls: list[tuple] = []
    calendar, market, macro, rankings, allweather = _services(calls)
    use_case = SettleTradingDay(calendar, market, market, macro, rankings, allweather)

    result = use_case.run("2026-12-14", now=datetime(2026, 12, 14, 18, 30))

    assert [step["name"] for step in result["steps"]] == [
        "ETF 日线终值",
        "指数日线",
        "复权审计",
        "宏观事实",
        "宏观广度",
        "每日排名",
        "全天候日度",
    ]
    assert calls == [
        ("market.ensure_daily", "2026-12-14", ("510300",)),
        ("market.ensure_index", "2026-12-14"),
        ("market.audit_adjustments",),
        ("macro.rebuild", "2026-12-14", "2026-12-14"),
        ("macro.rebuild_breadth", "2026-12-14"),
        ("rankings.build_day", "2026-12-14"),
        ("allweather.run_day_if_stale", "2026-12-14"),
    ]


def test_settle_refuses_before_final_bar():
    ensure_schemas()
    calls: list[tuple] = []
    calendar, market, macro, rankings, allweather = _services(calls, final_ready=False)
    use_case = SettleTradingDay(calendar, market, market, macro, rankings, allweather)

    try:
        use_case.run("2026-12-14", now=datetime(2026, 12, 14, 15, 30))
    except RuntimeError as exc:
        assert "16:15" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_rebuild_runs_steps_in_dependency_order():
    ensure_schemas()
    calls: list[tuple] = []
    calendar, market, macro, rankings, allweather = _services(calls)
    use_case = RebuildAllData(calendar, calendar, market, market, macro, rankings, allweather)

    use_case.run(
        RebuildRequest(
            start="2026-12-01",
            end="2026-12-03",
            reset_allweather=True,
        )
    )

    assert calls == [
        ("calendar.refresh", True),
        ("market.refresh_universe",),
        ("market.sync_static_etf_categories",),
        ("market.backfill_daily_full",),
        ("market.backfill_index",),
        ("market.backfill_shares_range", "2026-12-03"),
        ("market.detect_share_conversions",),
        ("market.audit_adjustments",),
        ("macro.rebuild", "2026-12-01", "2026-12-03"),
        ("macro.rebuild_breadth", "2026-12-03"),
        ("rankings.build_day", "2026-12-01"),
        ("rankings.build_day", "2026-12-02"),
        ("allweather.run", "2026-12-01", "2026-12-03", True),
    ]


def test_rebuild_seed_restores_history_and_fills_only_after_cutoff():
    ensure_schemas()
    _clear_derived()
    calls: list[tuple] = []
    calendar, market, macro, rankings, allweather = _services(calls)
    seed = _Seed(calls, "2026-12-01")
    use_case = RebuildAllData(calendar, calendar, market, market, macro, rankings, allweather, seed=seed)

    result = use_case.run(RebuildRequest(end="2026-12-03"))

    assert result["seed"]["cutoff"] == "2026-12-01"
    assert calls == [
        ("seed.restore", "2026-12-01"),
        ("market.sync_static_etf_categories",),
        ("macro.backfill_up_ratio_ma10",),
        ("calendar.refresh", True),
        ("market.refresh_universe",),
        ("market.backfill_daily_incremental", "2026-12-01"),
        ("market.backfill_index",),
        ("market.backfill_shares_range", "2026-12-03"),
        ("market.detect_share_conversions",),
        ("market.audit_adjustments",),
        ("macro.rebuild", "2015-01-05", "2026-12-03"),
        ("macro.rebuild_breadth", "2026-12-03"),
        ("rankings.build_day", "2026-12-01"),
        ("rankings.build_day", "2026-12-02"),
        ("allweather.run", "2015-01-05", "2026-12-03", True),
    ]


def test_rebuild_with_complete_seed_skips_online_steps_and_rebuilds_derived():
    ensure_schemas()
    _clear_derived()
    calls: list[tuple] = []
    calendar, market, macro, rankings, allweather = _services(calls)
    seed = _Seed(calls, "2026-12-03")
    use_case = RebuildAllData(calendar, calendar, market, market, macro, rankings, allweather, seed=seed)

    result = use_case.run(RebuildRequest(end="2026-12-03"))

    assert result["seed"]["cutoff"] == "2026-12-03"
    assert calls == [
        ("seed.restore", "2026-12-03"),
        ("market.sync_static_etf_categories",),
        ("macro.backfill_up_ratio_ma10",),
        ("calendar.refresh", True),
        ("macro.rebuild", "2015-01-05", "2026-12-03"),
        ("macro.rebuild_breadth", "2026-12-03"),
        ("rankings.build_day", "2026-12-01"),
        ("rankings.build_day", "2026-12-02"),
        ("allweather.run", "2015-01-05", "2026-12-03", True),
    ]
    assert [step["name"] for step in result["steps"]] == [
        "种子数据",
        "ETF 静态分类",
        "宏观10日均值补齐",
        "交易日历",
        "在线补齐",
        "宏观事实",
        "宏观广度（末日）",
        "每日排名",
        "全天候重建",
    ]
