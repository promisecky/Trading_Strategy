"""Ops 状态：数据水位 + 任务执行状态。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.runtime.tasks import TaskRunner
from pentad.application.runtime.watermarks import effective_watermarks
from pentad.core.db import get_conn


class StatusService:
    def __init__(self, tasks: TaskRunner) -> None:
        self.tasks = tasks

    def snapshot(self) -> dict[str, Any]:
        return {
            "server_now": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "watermarks": effective_watermarks(get_conn()),
            "tasks": self.tasks.status(),
        }
