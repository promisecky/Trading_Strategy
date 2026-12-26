"""调度时间表：日历/份额独立，盘后只看最新检查点，盘中每 60 秒。"""

from __future__ import annotations

from datetime import datetime


class _Tasks:
    def __init__(
        self,
        success: set[str] | None = None,
        active: set[str] | None = None,
        retry_blocked: set[str] | None = None,
    ) -> None:
        self.success = success or set()
        self.active = active or set()
        self.retry_blocked = retry_blocked or set()

    def was_successful(self, key: str) -> bool:
        return key in self.success

    def is_active(self, prefix: str | None = None) -> bool:
        return any(key.startswith(prefix or "") for key in self.active)

    def can_retry(self, key: str, cooldown_sec: float) -> bool:
        return key not in self.retry_blocked


class _Calendar:
    def __init__(self, trading_days: set[str], previous: dict[str, str]) -> None:
        self.trading_days = trading_days
        self.previous = previous

    def is_trading_day(self, day: str) -> bool:
        return day in self.trading_days

    def last_trading_day(self, day: str) -> str | None:
        return self.previous.get(day)


class _Action:
    def run(self, *args, **kwargs):
        return {}


class _App:
    def __init__(
        self,
        success: set[str] | None = None,
        active: set[str] | None = None,
        retry_blocked: set[str] | None = None,
    ) -> None:
        self.calendar = _Calendar(
            {"2026-12-14"},
            {"2026-12-13": "2026-12-11", "2026-12-12": "2026-12-11"},
        )
        self.etf_list = _Action()
        self.etf_auto_classify = _Action()
        self.shares = _Action()
        self.settlement = _Action()
        self.snapshot = _Action()
        self.tasks = _Tasks(success, active, retry_blocked)


def test_calendar_and_shares_are_independent_midnight_jobs():
    from pentad.scheduler.plan import due_jobs

    app = _App()
    assert {job.key for job in due_jobs(app, datetime(2026, 12, 14, 0, 9), None)} == {
        "etf_list:2026-12-14"
    }
    keys = {job.key for job in due_jobs(app, datetime(2026, 12, 14, 0, 10), None)}
    assert keys == {"etf_list:2026-12-14", "calendar:2026-12-14", "shares:2026-12-11"}

    app = _App(success={"etf_list:2026-12-14", "calendar:2026-12-14"})
    keys = {job.key for job in due_jobs(app, datetime(2026, 12, 14, 0, 10), None)}
    assert keys == {"shares:2026-12-11"}


def test_failed_job_waits_for_cooldown():
    from pentad.scheduler.plan import due_jobs

    app = _App(retry_blocked={"calendar:2026-12-14"})
    keys = {job.key for job in due_jobs(app, datetime(2026, 12, 14, 0, 10), None)}
    assert keys == {"etf_list:2026-12-14", "shares:2026-12-11"}


def test_new_etf_auto_classify_runs_daily_after_etf_list():
    from pentad.scheduler.plan import due_jobs

    app = _App(success={"etf_list:2026-12-14", "calendar:2026-12-14", "shares:2026-12-11"})
    assert due_jobs(app, datetime(2026, 12, 14, 0, 19), None) == []
    keys = {job.key for job in due_jobs(app, datetime(2026, 12, 14, 0, 20), None)}
    assert keys == {"etf_auto_classify:2026-12-14"}

    waiting_list = _App(success={"calendar:2026-12-14", "shares:2026-12-11"})
    keys = {job.key for job in due_jobs(waiting_list, datetime(2026, 12, 14, 0, 20), None)}
    assert keys == {"etf_list:2026-12-14"}

    done = _App(
        success={
            "etf_list:2026-12-14",
            "calendar:2026-12-14",
            "shares:2026-12-11",
            "etf_auto_classify:2026-12-14",
        }
    )
    assert due_jobs(done, datetime(2026, 12, 14, 0, 20), None) == []

    blocked = _App(
        success={"etf_list:2026-12-14", "calendar:2026-12-14", "shares:2026-12-11"},
        retry_blocked={"etf_auto_classify:2026-12-14"},
    )
    keys = {job.key for job in due_jobs(blocked, datetime(2026, 12, 14, 0, 20), None)}
    assert "etf_auto_classify:2026-12-14" not in keys


def test_settlement_only_runs_latest_due_checkpoint():
    from pentad.scheduler.plan import due_jobs

    app = _App(
        success={
            "etf_list:2026-12-14",
            "calendar:2026-12-14",
            "shares:2026-12-11",
            "etf_auto_classify:2026-12-14",
        }
    )
    keys = {job.key for job in due_jobs(app, datetime(2026, 12, 14, 18, 30), None)}
    assert keys == {"settlement:2026-12-14:18:30"}

    keys = {job.key for job in due_jobs(app, datetime(2026, 12, 14, 22, 30), None)}
    assert keys == {"settlement:2026-12-14:22:30"}


def test_snapshot_runs_every_60_seconds_in_session():
    from pentad.scheduler.plan import due_jobs

    app = _App(
        success={
            "etf_list:2026-12-14",
            "calendar:2026-12-14",
            "shares:2026-12-11",
            "etf_auto_classify:2026-12-14",
        }
    )
    assert due_jobs(app, datetime(2026, 12, 14, 9, 14), None) == []

    first = due_jobs(app, datetime(2026, 12, 14, 9, 15), None)
    assert [job.key for job in first] == ["snapshot:2026-12-14T09:15:00"]

    assert due_jobs(app, datetime(2026, 12, 14, 9, 15, 59), datetime(2026, 12, 14, 9, 15)) == []
    later = due_jobs(app, datetime(2026, 12, 14, 9, 16), datetime(2026, 12, 14, 9, 15))
    assert [job.key for job in later] == ["snapshot:2026-12-14T09:16:00"]

    assert due_jobs(app, datetime(2026, 12, 14, 11, 30), None) == []
    assert [job.key for job in due_jobs(app, datetime(2026, 12, 14, 13, 0), None)] == [
        "snapshot:2026-12-14T13:00:00"
    ]
    assert due_jobs(app, datetime(2026, 12, 14, 15, 5), None) == []
