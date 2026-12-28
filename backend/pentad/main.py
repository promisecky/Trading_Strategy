"""数据字典后端入口：日历 / 今日 / ETF / 宏观 / 排名 / 全天候。"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from pentad.api.routers.dictionary import allweather as allweather_api
from pentad.api.routers.dictionary import calendar as calendar_api
from pentad.api.routers.dictionary import etfs as etfs_api
from pentad.api.routers.dictionary import macro as macro_api
from pentad.api.routers.dictionary import rankings as rankings_api
from pentad.api.routers.ops import endpoints as ops_api
from pentad.api.routers.pages import flows as flows_api
from pentad.api.routers.pages import records as records_api
from pentad.api.routers.pages import today as today_api
from pentad.composition import build_application, build_services, ensure_schemas
from pentad.core.config import load_agent_env
from pentad.follow.api import router as follow_router
from pentad.scheduler import loop as scheduler_loop

app = FastAPI(title="Pentad Dictionary", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    load_agent_env()
    ensure_schemas()
    app.state.services = build_services()
    application = build_application()
    app.state.application = application
    scheduler_loop.start(application)


@app.on_event("shutdown")
def _shutdown() -> None:
    scheduler_loop.stop()
    application = getattr(app.state, "application", None)
    if application is not None:
        application.tasks.stop()


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "app": "pentad-dictionary"}


app.include_router(follow_router)
app.include_router(calendar_api.router)
app.include_router(etfs_api.router)
app.include_router(macro_api.router)
app.include_router(rankings_api.router)
app.include_router(today_api.router)
app.include_router(allweather_api.router)
app.include_router(records_api.router)
app.include_router(flows_api.router)
app.include_router(ops_api.router)
