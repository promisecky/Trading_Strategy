"""定时任务展示快照：下一次执行与状态映射。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.scheduler.schedule import schedule_payload


class _Calendar:
    dates = (
        "2026-12-11",
        "2026-12-14",
        "2026-12-15",
        "2026-12-16",
    )

    def is_trading_day(self, day: str) -> bool:
        return day in self.dates

    def next_trading_day(self, day: str) -> str | None:
        return next((value for value in self.dates if value > day), None)

    def last_trading_day(self, on_or_before: str) -> str | None:
        earlier = [value for value in self.dates if value <= on_or_before]
        return earlier[-1] if earlier else None

    def trading_days(self) -> list[str]:
        return list(self.dates)


class _Tasks:
    def __init__(self, active: dict[str, Any] | None = None, recent: list[dict[str, Any]] | None = None):
        self._active = active
        self._recent = recent or []

    def status(self) -> dict[str, Any]:
        return {"active": self._active, "recent": self._recent}


class _App:
    def __init__(self, tasks: _Tasks, calendar: _Calendar | None = None) -> None:
        self.tasks = tasks
        self.calendar = calendar or _Calendar()


def _jobs(app: _App, now: datetime, last_snapshot: datetime | None = None) -> dict[str, dict[str, Any]]:
    payload = schedule_payload(app, now, last_snapshot)
    return {job["key"]: job for job in payload["jobs"]}


def test_schedule_has_six_jobs_and_next_times() -> None:
    jobs = _jobs(_App(_Tasks()), datetime(2026, 12, 14, 23, 30))

    assert list(jobs) == [
        "etf_list",
        "etf_auto_classify",
        "calendar",
        "snapshot",
        "settlement",
        "shares",
    ]
    assert jobs["etf_list"]["next_run_at"] == "2026-12-15 00:05:00"
    assert jobs["etf_auto_classify"]["next_run_at"] == "2026-12-15 00:20:00"
    assert jobs["calendar"]["next_run_at"] == "2026-12-15 00:10:00"
    assert jobs["shares"]["next_run_at"] == "2026-12-15 00:10:00"
    assert jobs["snapshot"]["next_run_at"] == "2026-12-15 09:15:00"
    assert jobs["settlement"]["next_run_at"] == "2026-12-15 18:30:00"
    assert jobs["settlement"]["cycle_seconds"] == 72000
    assert jobs["etf_list"]["python_method"] == "pentad.application.commands.etf_list.RefreshEtfList.run"
    assert (
        jobs["etf_auto_classify"]["python_method"]
        == "pentad.application.commands.etf_auto_classify.AutoClassifyNewEtfs.run"
    )
    assert "etf_category" in jobs["etf_auto_classify"]["tables"]
    assert jobs["calendar"]["python_method"] == "pentad.application.commands.calendar.RefreshCalendar.run"
    assert "trade_calendar" in jobs["calendar"]["tables"]


def test_snapshot_next_tick_and_active_task_mapping() -> None:
    active = {
        "id": "t1",
        "task_key": "snapshot:2026-12-15T10:00:00",
        "task": "盘中快照",
        "status": "running",
        "started_at": "2026-12-15 10:00:00",
        "finished_at": None,
        "detail": "宏观 breadth60=0.5",
        "error": None,
    }
    jobs = _jobs(
        _App(_Tasks(active=active)),
        datetime(2026, 12, 15, 10, 0, 5),
        last_snapshot=datetime(2026, 12, 15, 9, 59, 55),
    )

    job = jobs["snapshot"]
    assert job["status"] == "running"
    assert job["active"]["id"] == "t1"
    assert job["active_elapsed_sec"] == 5
    assert job["next_run_at"] == "2026-12-15 10:00:55"
    assert jobs["calendar"]["status"] == "idle"


def test_settlement_next_checkpoint_after_morning() -> None:
    jobs = _jobs(_App(_Tasks()), datetime(2026, 12, 15, 10, 0))
    job = jobs["settlement"]
    assert job["next_run_at"] == "2026-12-15 18:30:00"
    assert job["cycle_seconds"] == 72000
