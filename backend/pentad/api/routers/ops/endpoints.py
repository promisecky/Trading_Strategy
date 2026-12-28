"""数据运维 API：状态、水位、手动触发。

所有动作都提交给 TaskRunner，不在请求线程里跑长任务。
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from pentad.application.commands.rebuild import RebuildRequest
from pentad.application.commands.repair import DerivedRepairRequest
from pentad.application.runtime.tasks import TaskBusyError, TaskFn
from pentad.composition import get_application
from pentad.finance.marketdata import quality
from pentad.scheduler import loop as scheduler_loop
from pentad.scheduler.schedule import schedule_payload

router = APIRouter(prefix="/api/ops", tags=["ops"])


class SharesBackfillBody(BaseModel):
    date: Optional[str] = None  # noqa: UP045
    start: Optional[str] = None  # noqa: UP045
    end: Optional[str] = None  # noqa: UP045
    recent_days: int = 2


class RepairBody(BaseModel):
    start: Optional[str] = None  # noqa: UP045
    end: Optional[str] = None  # noqa: UP045


class RebuildBody(BaseModel):
    start: Optional[str] = None  # noqa: UP045
    end: Optional[str] = None  # noqa: UP045
    marketdata: bool = True
    shares: bool = True
    macro: bool = True
    rankings: bool = True
    allweather: bool = True
    reset_allweather: bool = False
    breadth_end_only: bool = True
    use_seed: bool = True


def _submit(name: str, task: str, fn: TaskFn) -> dict[str, Any]:
    application = get_application()
    key = f"{name}:manual:{datetime.now().strftime('%Y%m%d%H%M%S')}"
    try:
        status = application.tasks.submit(key, task, fn)
    except TaskBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"task_id": status.id, "status": status.status}


@router.get("/status")
def status() -> dict[str, Any]:
    data = get_application().status.snapshot()
    data["scheduler"] = scheduler_loop.status()
    return data


@router.get("/schedule")
def schedule() -> dict[str, Any]:
    """定时任务页：时间表、下一次执行、运行状态与代码落点。"""
    application = get_application()
    now = datetime.now()
    scheduler = scheduler_loop.status()
    last_snapshot_at = None
    if scheduler.get("last_snapshot_at"):
        try:
            last_snapshot_at = datetime.strptime(
                str(scheduler["last_snapshot_at"]), "%Y-%m-%d %H:%M:%S"
            )
        except ValueError:
            last_snapshot_at = None
    return {
        "server_now": now.strftime("%Y-%m-%d %H:%M:%S"),
        "scheduler": scheduler,
        **schedule_payload(application, now, last_snapshot_at),
    }


@router.get("/tasks")
def tasks() -> dict[str, Any]:
    return get_application().tasks.status()


@router.get("/tasks/{task_id}")
def task_detail(task_id: str) -> dict[str, Any]:
    status = get_application().tasks.get(task_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"unknown task: {task_id}")
    return asdict(status)


@router.post("/calendar/refresh")
def refresh_calendar() -> dict[str, Any]:
    application = get_application()
    return _submit("calendar", "刷新交易日历", lambda report: application.calendar.run(report))


@router.post("/shares/backfill")
def backfill_shares(body: SharesBackfillBody) -> dict[str, Any]:
    application = get_application()
    if body.date:
        return _submit(
            "shares",
            "补全份额",
            lambda report: application.shares.run(body.date, recent_days=body.recent_days, report=report),
        )
    if body.start and body.end:
        return _submit(
            "shares",
            "补全份额",
            lambda report: application.shares.run_range(body.start, body.end, report=report),
        )
    return _submit(
        "shares",
        "补全份额",
        lambda report: application.shares.run_for_previous(report=report),
    )


class FlowsRefreshBody(BaseModel):
    full: bool = False


@router.post("/flows/refresh")
def refresh_flows(body: Optional[FlowsRefreshBody] = None) -> dict[str, Any]:  # noqa: UP045
    """份额流量物化表刷新（探索性功能，手动触发；full=true 全量重建）。"""
    application = get_application()
    full = bool(body.full) if body is not None else False
    return _submit("flows", "重建份额流量", lambda report: application.flows.run(full=full, report=report))


@router.get("/quality")
def data_quality(limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]:
    """只读运行 ETF 原始数据与派生口径自检，并附带建议的派生修复计划。"""
    report = quality.run_self_check(
        limit=max(1, min(int(limit), 100)),
        include_theme_growth=include_theme_growth,
    )
    return {**report.to_dict(), "repair_plan": quality.suggest_repair_plan(report)}


@router.post("/repair")
def repair(body: Optional[RepairBody] = None) -> dict[str, Any]:  # noqa: UP045
    """提交派生数据修复任务：指定区间则修复区间，否则消费待修复历史变化。"""
    application = get_application()
    if body is not None and body.start and body.end:
        request = DerivedRepairRequest(start=body.start, end=body.end, reason="手动区间修复")

        def run_range(report) -> dict[str, Any]:
            result = application.repair.run(request, report)
            if not result.get("skipped"):
                result["pending_ack"] = application.repair.acknowledge(
                    rebuilt_from=str(result["start"]),
                    rebuilt_until=str(result["end"]),
                )
            return result

        return _submit("repair", "修复派生数据", run_range)
    return _submit(
        "repair",
        "修复派生数据",
        lambda report: application.repair.refresh_pending(report=report),
    )


@router.post("/rebuild")
def rebuild(body: RebuildBody) -> dict[str, Any]:
    application = get_application()
    request = RebuildRequest(
        start=body.start,
        end=body.end,
        marketdata=body.marketdata,
        shares=body.shares,
        macro=body.macro,
        rankings=body.rankings,
        allweather=body.allweather,
        reset_allweather=body.reset_allweather,
        breadth_end_only=body.breadth_end_only,
        use_seed=body.use_seed,
    )
    return _submit("rebuild", "全量重建", lambda report: application.rebuild.run(request, report))
