"""Pentad 独立策略子系统的集成挂载入口。

与主系统共用同一个 uvicorn 进程, 但使用独立数据库(SQLite: ~/.etf-monitor/pentad/dailyscope.db)、
独立数据链路与独立调度线程; 原 pentad 策略/引擎/路由代码保持原样, 仅在 main.py 中做追加式挂载:

    app.mount("/api/pentad", pentad_app)   -> 外部访问路径 /api/pentad/api/...

嵌套 FastAPI 子应用的 lifespan 不会由 Starlette 自动触发, 因此由主应用 lifespan
显式调用 start_pentad()/stop_pentad()。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, FastAPI

from pentad.api.routers.dictionary import allweather as allweather_api
from pentad.api.routers.dictionary import calendar as calendar_api
from pentad.api.routers.dictionary import etfs as etfs_api
from pentad.api.routers.dictionary import macro as macro_api
from pentad.api.routers.dictionary import rankings as rankings_api
from pentad.api.routers.ops import endpoints as ops_api
from pentad.api.routers.pages import flows as flows_api
from pentad.api.routers.pages import records as records_api
from pentad.api.routers.pages import today as today_api
from pentad.composition import Application, build_application, build_services, ensure_schemas
from pentad.core.config import load_agent_env
from pentad.follow.api import router as follow_router
from pentad.scheduler import loop as scheduler_loop

_ROUTERS: tuple[APIRouter, ...] = (
    follow_router,
    calendar_api.router,
    etfs_api.router,
    macro_api.router,
    rankings_api.router,
    today_api.router,
    allweather_api.router,
    records_api.router,
    flows_api.router,
    ops_api.router,
)

pentad_app = FastAPI(title="Pentad Dictionary", version="0.1.0")
for _router in _ROUTERS:
    pentad_app.include_router(_router)


@pentad_app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "app": "pentad-dictionary"}


_RUNTIME: dict[str, Application | None] = {"application": None}


def start_pentad() -> None:
    """建表 → 构造服务 → 启动 Pentad 调度线程(全链路与 pentad 原 main.py 一致)。"""
    load_agent_env()
    ensure_schemas()
    build_services()
    application = build_application()
    _RUNTIME["application"] = application
    scheduler_loop.start(application)


def stop_pentad() -> None:
    scheduler_loop.stop()
    application = _RUNTIME.pop("application", None)
    if application is not None:
        application.tasks.stop()
