"""Pentad 集成回归: 子应用挂载路径/路由前缀与主系统路由互不遮蔽。

Pentad 原策略与路由代码保持原样, 通过 main.py 的 app.mount("/api/pentad", pentad_app)
接入同一进程; 本文件不触发 lifespan(避免测试写库/起调度线程)。
"""

from __future__ import annotations

from fastapi.routing import Mount

from main import app
from pentad.integration import pentad_app

PENTAD_PREFIXES = {
    "/api/calendar",
    "/api/etfs",
    "/api/macro",
    "/api/rankings",
    "/api/today",
    "/api/allweather",
    "/api/records",
    "/api/ops",
}


def test_pentad_subapp_mount_registered() -> None:
    mounts = [route for route in app.routes if isinstance(route, Mount) and getattr(route, "path", "") == "/api/pentad"]
    assert len(mounts) == 1
    assert mounts[0].app is pentad_app
    # 主系统健康检查仍保留, 未被 Pentad 的 /api/health 遮蔽
    assert any(getattr(route, "path", None) == "/api/health" for route in app.routes)


def test_pentad_routers_keep_original_prefixes() -> None:
    prefixes = {getattr(getattr(route, "original_router", None), "prefix", None) for route in pentad_app.routes}
    assert PENTAD_PREFIXES <= prefixes


def test_pentad_data_home_is_separate_from_main_db() -> None:
    from pentad.core import config as pentad_config

    assert pentad_config.DB_PATH.name == "dailyscope.db"
    assert pentad_config.HOME != pentad_config.DB_PATH.parent.parent
