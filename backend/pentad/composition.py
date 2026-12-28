"""组合根：构造模块服务并注册模块 schema。

这是唯一允许同时 import 多个业务模块的顶层文件；模块之间不得互相 import 实现，
只能依赖对方 api.py 的 Protocol。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pentad.application.agent import get_category_agent_service
from pentad.application.commands.calendar import RefreshCalendar
from pentad.application.commands.classification import ManageEtfClassification
from pentad.application.commands.etf_auto_classify import AutoClassifyNewEtfs
from pentad.application.commands.etf_list import RefreshEtfList
from pentad.application.commands.flows import RefreshEtfFlows
from pentad.application.commands.rebuild import RebuildAllData
from pentad.application.commands.repair import RepairDerivedData
from pentad.application.commands.settlement import SettleTradingDay
from pentad.application.commands.shares import BackfillShares
from pentad.application.commands.snapshot import CaptureIntradaySnapshot
from pentad.application.runtime.status import StatusService
from pentad.application.runtime.tasks import TaskRunner
from pentad.application.seed import SeedStore
from pentad.core import pipeline_schema
from pentad.core import schema as core_schema
from pentad.core.db import get_conn
from pentad.finance import schema as finance_schema
from pentad.finance.allweather import schema as allweather_schema
from pentad.finance.allweather.api import AllWeatherAPI
from pentad.finance.allweather.api import get_api as get_allweather_api
from pentad.finance.api import (
    MacroAPI,
    MarketDataAPI,
    RankingAPI,
    get_macro_api,
    get_market_api,
    get_ranking_api,
)
from pentad.finance.calendar import schema as calendar_schema
from pentad.finance.calendar.api import CalendarAPI
from pentad.finance.calendar.api import get_api as get_calendar_api
from pentad.finance.today import schema as today_schema


@dataclass(frozen=True)
class Services:
    """进程内模块服务集合；后续 Phase 逐个加入 allweather/today/trades。"""

    calendar: CalendarAPI
    market: MarketDataAPI
    macro: MacroAPI
    rankings: RankingAPI
    allweather: AllWeatherAPI


def build_services() -> Services:
    return Services(
        calendar=get_calendar_api(),
        market=get_market_api(),
        macro=get_macro_api(),
        rankings=get_ranking_api(),
        allweather=get_allweather_api(),
    )


@dataclass(frozen=True)
class Application:
    """应用层用例集合；调度器、Ops API 都从这里取动作。"""

    calendar: RefreshCalendar
    etf_list: RefreshEtfList
    etf_auto_classify: AutoClassifyNewEtfs
    etf_classification: ManageEtfClassification
    shares: BackfillShares
    flows: RefreshEtfFlows
    rebuild: RebuildAllData
    settlement: SettleTradingDay
    snapshot: CaptureIntradaySnapshot
    repair: RepairDerivedData
    status: StatusService
    tasks: TaskRunner


_APPLICATION: Application | None = None


def build_application() -> Application:
    global _APPLICATION
    services = build_services()
    tasks = TaskRunner()
    repair = RepairDerivedData(
        services.calendar,
        services.market,
        services.macro,
        services.rankings,
        services.allweather,
    )
    application = Application(
        calendar=RefreshCalendar(services.calendar),
        etf_list=RefreshEtfList(services.market),
        etf_auto_classify=AutoClassifyNewEtfs(get_category_agent_service()),
        etf_classification=ManageEtfClassification(services.market),
        shares=BackfillShares(services.calendar, services.market, repair=repair),
        flows=RefreshEtfFlows(),
        rebuild=RebuildAllData(
            services.calendar,
            services.market,
            services.macro,
            services.rankings,
            services.allweather,
            seed=SeedStore(),
            repair=repair,
        ),
        settlement=SettleTradingDay(
            services.calendar,
            services.market,
            services.macro,
            services.rankings,
            services.allweather,
            repair=repair,
        ),
        snapshot=CaptureIntradaySnapshot(
            services.calendar,
            services.market,
            services.allweather,
        ),
        repair=repair,
        status=StatusService(tasks),
        tasks=tasks,
    )
    _APPLICATION = application
    return application


def get_application() -> Application:
    if _APPLICATION is None:
        return build_application()
    return _APPLICATION


def ensure_schemas(conn: Any = None) -> None:
    """按依赖顺序建表：core → calendar → facts → allweather → today → ops。"""

    conn = conn or get_conn()
    core_schema.ensure_schema(conn)
    calendar_schema.ensure_schema(conn)
    finance_schema.ensure_schema(conn)
    allweather_schema.ensure_schema(conn)
    today_schema.ensure_schema(conn)
    pipeline_schema.ensure_schema(conn)
