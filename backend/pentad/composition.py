"""组合根：构造模块服务、装配应用用例并注册模块 schema。

这是全仓唯一允许调用 finance 工厂（`get_*_reader()/get_*_writer()`）的文件；
模块之间不得互相 import 实现，只能依赖对方 api.py 的 Protocol。routes 与 scheduler
只消费这里装配好的 `Application`（命令 + 注入式读模型 + `Readers` 只读集合）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pentad.application.agent import CategoryAgentService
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
from pentad.application.queries.readers import Readers
from pentad.application.queries.records import RecordsQueries
from pentad.application.queries.today_overview import TodayOverviewQueries
from pentad.application.runtime.status import StatusService
from pentad.application.runtime.tasks import TaskRunner
from pentad.application.seed import SeedStore
from pentad.core import pipeline_schema
from pentad.core import schema as core_schema
from pentad.core.db import get_conn
from pentad.finance.allweather_api import get_allweather_reader, get_allweather_writer
from pentad.finance.calendar_api import get_calendar_reader, get_calendar_writer
from pentad.finance.classification_api import (
    get_classification_reader,
    get_classification_writer,
)
from pentad.finance.data import (
    allweather_schema,
    calendar_schema,
    classification_schema,
    macro_schema,
    marketdata_schema,
    quality_schema,
    rankings_schema,
    today_schema,
)
from pentad.finance.macro_api import get_macro_reader, get_macro_writer
from pentad.finance.marketdata_api import (
    get_etf_flows_reader,
    get_etf_flows_writer,
    get_market_reader,
    get_market_writer,
)
from pentad.finance.quality_api import get_quality_reader, get_quality_writer
from pentad.finance.rankings_api import get_ranking_reader, get_ranking_writer
from pentad.finance.today_api import get_today_reader, get_today_writer


def build_readers() -> Readers:
    """装配应用层唯一只读依赖集合；工厂调用只发生在这里（模块边界守则）。"""
    return Readers(
        calendar=get_calendar_reader(),
        market=get_market_reader(),
        macro=get_macro_reader(),
        rankings=get_ranking_reader(),
        allweather=get_allweather_reader(),
        today=get_today_reader(),
        classification=get_classification_reader(),
        quality=get_quality_reader(),
        flows=get_etf_flows_reader(),
    )


@dataclass(frozen=True)
class Application:
    """应用层用例与读模型集合；调度器与 API router 都只从这里取。"""

    readers: Readers
    calendar: RefreshCalendar
    etf_list: RefreshEtfList
    etf_auto_classify: AutoClassifyNewEtfs
    etf_classification: ManageEtfClassification
    etf_agent: CategoryAgentService
    shares: BackfillShares
    flows: RefreshEtfFlows
    rebuild: RebuildAllData
    settlement: SettleTradingDay
    snapshot: CaptureIntradaySnapshot
    repair: RepairDerivedData
    today: TodayOverviewQueries
    records: RecordsQueries
    status: StatusService
    tasks: TaskRunner


_APPLICATION: Application | None = None


def build_application() -> Application:
    """装配应用用例与读模型：每个对象只注入其所需的最窄 Protocol。

    所有工厂返回进程内单例，同一模块的 Reader/Writer 是同一实现对象；
    写入路径保持唯一（SOP §5）：官方表只经结算/重建用例，快照只经盘中用例。
    """
    global _APPLICATION
    readers = build_readers()
    tasks = TaskRunner()
    market_writer = get_market_writer()
    repair = RepairDerivedData(
        readers.calendar,
        get_quality_reader(),
        get_quality_writer(),
        get_macro_writer(),
        get_ranking_writer(),
        get_allweather_writer(),
    )
    etf_agent = CategoryAgentService(readers, get_classification_writer())
    application = Application(
        readers=readers,
        calendar=RefreshCalendar(readers.calendar, get_calendar_writer()),
        etf_list=RefreshEtfList(market_writer),
        etf_auto_classify=AutoClassifyNewEtfs(etf_agent, readers.classification),
        etf_classification=ManageEtfClassification(get_classification_writer()),
        etf_agent=etf_agent,
        shares=BackfillShares(readers.calendar, market_writer, repair=repair),
        flows=RefreshEtfFlows(get_etf_flows_writer()),
        rebuild=RebuildAllData(
            readers.calendar,
            get_calendar_writer(),
            market_writer,
            get_classification_writer(),
            get_macro_writer(),
            get_ranking_writer(),
            get_allweather_writer(),
            seed=SeedStore(),
            repair=repair,
        ),
        settlement=SettleTradingDay(
            readers.calendar,
            readers.market,
            market_writer,
            get_macro_writer(),
            get_ranking_writer(),
            get_allweather_writer(),
            repair=repair,
        ),
        snapshot=CaptureIntradaySnapshot(
            readers.calendar,
            readers.market,
            readers.allweather,
            rankings=get_ranking_reader(),
            today_reader=readers.today,
            today_writer=get_today_writer(),
        ),
        repair=repair,
        today=TodayOverviewQueries(readers),
        records=RecordsQueries(readers),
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
    marketdata_schema.ensure_schema(conn)
    classification_schema.ensure_schema(conn)
    macro_schema.ensure_schema(conn)
    rankings_schema.ensure_schema(conn)
    quality_schema.ensure_schema(conn)
    allweather_schema.ensure_schema(conn)
    today_schema.ensure_schema(conn)
    pipeline_schema.ensure_schema(conn)
