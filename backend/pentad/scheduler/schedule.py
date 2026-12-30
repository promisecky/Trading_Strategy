"""定时任务展示快照：计划时间、下一次运行、状态、写入表与 Python 入口。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pentad.scheduler.plan import (
    RETRY_COOLDOWN_SEC,
    SETTLEMENT_TIMES,
    SNAPSHOT_INTERVAL_SEC,
    SchedulerApp,
)

SCHEDULE_SCHEDULER_ENTRY = (
    "pentad.scheduler.plan.due_jobs → app.scheduler.loop._loop → "
    "pentad.application.runtime.tasks.TaskRunner.submit"
)

_JOBS: tuple[dict[str, Any], ...] = (
    {
        "key": "etf_list",
        "name": "ETF 清单同步",
        "task_name": "刷新 ETF 清单",
        "schedule": "每天 00:05",
        "schedule_detail": "每日 00:05 同步全量 ETF 清单；新标的入库，连续缺席标的按宽限期标记退市",
        "action": (
            "刷新在册 ETF 清单：更新代码、名称、类型、跟踪指数、上市日和状态；"
            "连续缺席且超过宽限期的标的标记为退市。不直接回填行情与份额。"
        ),
        "tables": ["etfs"],
        "python_method": "pentad.application.commands.etf_list.RefreshEtfList.run",
        "python_impl": [
            "pentad.finance.marketdata.service.MarketDataService.refresh_universe",
            "pentad.finance.marketdata.jobs.refresh_etf_list",
        ],
        "prefixes": ("etf_list:",),
    },
    {
        "key": "etf_auto_classify",
        "name": "新增 ETF 自动分类",
        "task_name": "新增 ETF 自动分类",
        "schedule": "每天 00:20（当天 ETF 清单同步成功后）",
        "schedule_detail": (
            "每日 00:20 且当天 ETF 清单同步成功后检查在册未分类 ETF；存在时按批调用内嵌分类 Agent，"
            "只把受控分类/暴露建议经后端校验写入；无缺失时不调用模型，失败后 30 分钟冷却重试"
        ),
        "action": (
            "发现未分类 ETF 后调用内嵌分类 Agent（密钥读取后端环境变量）分析，"
            "仅对本次目标新代码写入分类/行业暴露；不覆盖已有分类、不自动修改板块关联元数据；"
            "变更递增分类版本并记录待修复日志，不直接重算派生数据。"
        ),
        "tables": ["etf_category", "etf_industry_exposure", "etf_data_change", "app_meta"],
        "python_method": "pentad.application.commands.etf_auto_classify.AutoClassifyNewEtfs.run",
        "python_impl": [
            "pentad.application.agent.service.CategoryAgentService.chat",
            "pentad.application.agent.service.CategoryAgentService.apply_changes",
            "pentad.finance.classification.repositories.classification_admin.save_category_association",
            "pentad.finance.classification.repositories.classification_admin.save_industry_exposures",
        ],
        "prefixes": ("etf_auto_classify:",),
    },
    {
        "key": "calendar",
        "name": "交易日历拉取",
        "task_name": "刷新交易日历",
        "schedule": "每天 00:10（含周末）",
        "schedule_detail": "每日 00:10 刷新；失败后按调度冷却每 10 分钟重试",
        "action": "刷新源端交易日历并全量替换 trade_calendar，成功时更新 calendar 水位。",
        "tables": ["trade_calendar", "pipeline_watermark"],
        "python_method": "pentad.application.commands.calendar.RefreshCalendar.run",
        "python_impl": [
            "pentad.finance.calendar.internal.service.CalendarService.refresh",
            "pentad.finance.calendar.internal.repository.replace_all",
        ],
        "prefixes": ("calendar:",),
    },
    {
        "key": "snapshot",
        "name": "盘中链路拉取",
        "task_name": "盘中快照",
        "schedule": "交易日 09:15–11:30 / 13:00–15:05，每 60 秒",
        "schedule_detail": "仅由定时任务触发；交易时段每 60 秒抓取一批行情，宏观、进攻/防御排名与策略 preview 同批写入",
        "action": "抓取实时行情，计算盘中宏观广度、生成进攻/防御排名快照与全天候/纯进攻策略 preview；不写正式事实表。",
        "tables": ["fact_macro_intraday", "today_snapshot"],
        "python_method": "pentad.application.commands.snapshot.CaptureIntradaySnapshot.run",
        "python_impl": [
            "pentad.finance.today.sampling.intraday.compute",
            "pentad.finance.rankings.build.build_intraday_rankings",
            "pentad.finance.today.data.store.save_snapshot",
        ],
        "prefixes": ("snapshot:",),
    },
    {
        "key": "settlement",
        "name": "盘后收盘链路",
        "task_name": "盘后确认",
        "schedule": "交易日 18:30 / 22:30",
        "schedule_detail": "仅收盘后任务触发：18:30 首次结算；22:30 最终覆核并允许重跑",
        "action": "补齐 ETF/指数日线、复权审计、宏观事实与广度、进攻/防御排名和全天候日度；"
        "发现历史变化或自检失败时自动重算受影响派生数据并刷新水位。",
        "tables": [
            "etf_daily",
            "index_daily",
            "etfs",
            "indices",
            "etf_adjust_event",
            "etf_adjust_state",
            "etf_data_change",
            "fact_macro_daily",
            "fact_macro_breadth",
            "fact_macro_split_daily",
            "fact_macro_split_event",
            "ranking_run",
            "ranking_daily",
            "ranking_detail_daily",
            "allweather_state_daily",
            "allweather_position_daily",
            "allweather_pnl_daily",
            "allweather_trade_ledger",
            "strategy_state_daily",
            "strategy_position_daily",
            "strategy_pnl_daily",
            "strategy_trade_ledger",
            "pipeline_watermark",
        ],
        "python_method": "pentad.application.commands.settlement.SettleTradingDay.run",
        "python_impl": [
            "pentad.finance.marketdata.service.MarketDataService.ensure_daily",
            "pentad.finance.marketdata.service.MarketDataService.ensure_index",
            "pentad.finance.marketdata.service.MarketDataService.audit_adjustments",
            "pentad.finance.macro.build.rebuild_macro",
            "pentad.finance.rankings.build.build_day",
            "pentad.finance.allweather.runtime.pipeline.run_day_if_stale",
            "pentad.finance.allweather.runtime.peers.run_peer_day_if_stale",
        ],
        "prefixes": ("settlement:", "settle:"),
    },
    {
        "key": "shares",
        "name": "每晚份额拉取",
        "task_name": "补全份额",
        "schedule": "每天 00:10（补上一交易日，T+1）",
        "schedule_detail": "每日 00:10 补上一个交易日；强制重拉最近 2 个交易日，幂等 upsert",
        "action": "补全上一交易日全市场 ETF 份额，识别份额拆分/申赎并触发受影响派生数据修复，更新 shares 水位。",
        "tables": [
            "etf_shares",
            "etf_share_scale",
            "etf_data_change",
            "fact_macro_split_daily",
            "fact_macro_split_event",
            "pipeline_watermark",
        ],
        "python_method": "pentad.application.commands.shares.BackfillShares.run",
        "python_impl": [
            "pentad.finance.marketdata.service.MarketDataService.ensure_shares",
            "pentad.finance.marketdata.jobs.backfill_shares",
        ],
        "prefixes": ("shares:",),
    },
)


def _format(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _next_trading_day(calendar: Any, day: str) -> str | None:
    next_day = calendar.next_trading_day(day) if hasattr(calendar, "next_trading_day") else None
    if next_day:
        return next_day
    dates = calendar.trading_days() if hasattr(calendar, "trading_days") else []
    return next((value for value in dates if value > day), None)


def _next_daily(now: datetime, hour: int, minute: int) -> datetime:
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


def _in_snapshot_window(now: datetime) -> bool:
    hm = (now.hour, now.minute)
    return (9, 15) <= hm < (11, 30) or (13, 0) <= hm < (15, 5)


def _next_snapshot(
    now: datetime, calendar: Any, last_snapshot_at: datetime | None
) -> datetime | None:
    today = now.date().isoformat()
    hm = (now.hour, now.minute)
    if calendar.is_trading_day(today):
        if hm < (9, 15):
            return now.replace(hour=9, minute=15, second=0, microsecond=0)
        if (9, 15) <= hm < (11, 30) or (13, 0) <= hm < (15, 5):
            if last_snapshot_at and last_snapshot_at.date() == now.date():
                candidate = last_snapshot_at + timedelta(seconds=SNAPSHOT_INTERVAL_SEC)
                if candidate > now:
                    return candidate
            return now
        if (11, 30) <= hm < (13, 0):
            return now.replace(hour=13, minute=0, second=0, microsecond=0)
    next_day = _next_trading_day(calendar, today)
    if not next_day:
        return None
    return datetime.strptime(next_day, "%Y-%m-%d").replace(hour=9, minute=15)


def _next_settlement(now: datetime, calendar: Any) -> datetime | None:
    today = now.date().isoformat()
    if calendar.is_trading_day(today):
        for hour, minute in SETTLEMENT_TIMES:
            candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate > now:
                return candidate
    next_day = _next_trading_day(calendar, today)
    if not next_day:
        return None
    return datetime.strptime(next_day, "%Y-%m-%d").replace(hour=18, minute=30)


def _settlement_cycle(next_at: datetime, calendar: Any) -> int | None:
    if (next_at.hour, next_at.minute) == (22, 30):
        previous = next_at.replace(hour=18, minute=30)
    else:
        previous_day = calendar.last_trading_day(
            (next_at.date() - timedelta(days=1)).isoformat()
        )
        if not previous_day:
            return None
        previous = datetime.strptime(previous_day, "%Y-%m-%d").replace(hour=22, minute=30)
    seconds = int((next_at - previous).total_seconds())
    return seconds if seconds > 0 else None


def _next_run(
    key: str,
    now: datetime,
    calendar: Any,
    last_snapshot_at: datetime | None,
) -> tuple[datetime | None, int | None]:
    if key == "etf_list":
        return _next_daily(now, 0, 5), 86_400
    if key == "etf_auto_classify":
        return _next_daily(now, 0, 20), 86_400
    if key in ("calendar", "shares"):
        return _next_daily(now, 0, 10), 86_400
    if key == "settlement":
        next_at = _next_settlement(now, calendar)
        return next_at, _settlement_cycle(next_at, calendar) if next_at else None
    if key == "snapshot":
        return (
            _next_snapshot(now, calendar, last_snapshot_at),
            SNAPSHOT_INTERVAL_SEC if _in_snapshot_window(now) else None,
        )
    return None, None


def _trim_task(task: dict[str, Any] | None) -> dict[str, Any] | None:
    if not task:
        return None
    return {
        key: task.get(key)
        for key in (
            "id",
            "task_key",
            "task",
            "status",
            "started_at",
            "finished_at",
            "detail",
            "error",
        )
    }


def _matches(task: dict[str, Any] | None, prefixes: tuple[str, ...]) -> bool:
    if not task:
        return False
    key = str(task.get("task_key") or "")
    return any(key.startswith(prefix) for prefix in prefixes)


def _last_task(
    recent: list[dict[str, Any]], prefixes: tuple[str, ...]
) -> dict[str, Any] | None:
    for task in recent:
        if _matches(task, prefixes):
            return _trim_task(task)
    return None


def schedule_payload(
    app: SchedulerApp,
    now: datetime,
    last_snapshot_at: datetime | None,
) -> dict[str, Any]:
    """返回六个定时任务的当前展示快照。"""
    task_status = app.tasks.status()
    active = task_status.get("active")
    recent = task_status.get("recent") or []
    jobs: list[dict[str, Any]] = []

    for meta in _JOBS:
        prefixes = meta["prefixes"]
        active_task = _trim_task(active) if _matches(active, prefixes) else None
        last = _last_task(recent, prefixes)
        next_at, cycle_seconds = _next_run(meta["key"], now, app.calendar, last_snapshot_at)
        if active_task is not None:
            status = str(active_task.get("status") or "running")
        elif last is not None:
            status = str(last.get("status") or "idle")
        else:
            status = "idle"
        elapsed = None
        if active_task is not None:
            started = _parse(active_task.get("started_at"))
            if started is not None:
                elapsed = max(0, int((now - started).total_seconds()))
        jobs.append(
            {
                "key": meta["key"],
                "name": meta["name"],
                "task_name": meta["task_name"],
                "schedule": meta["schedule"],
                "schedule_detail": meta["schedule_detail"],
                "action": meta["action"],
                "tables": meta["tables"],
                "python_method": meta["python_method"],
                "python_impl": meta["python_impl"],
                "next_run_at": _format(next_at),
                "seconds_until_next": (
                    max(0, int((next_at - now).total_seconds())) if next_at else None
                ),
                "cycle_seconds": cycle_seconds,
                "status": status,
                "active": active_task,
                "active_elapsed_sec": elapsed,
                "last": last,
            }
        )

    return {
        "active_task": _trim_task(active),
        "jobs": jobs,
        "task_log": "ops_task_run",
        "scheduler_entry": SCHEDULE_SCHEDULER_ENTRY,
        "retry_cooldown_sec": RETRY_COOLDOWN_SEC,
    }
