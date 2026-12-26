"""进程内任务执行器：同一时间只跑一个写入/重算任务。

调度器和 Ops 手动触发都通过这里提交任务；这样不会出现两条链路同时写库。
"""

from __future__ import annotations

import json
import queue
import sqlite3
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Callable

from pentad.core.db import get_conn

Report = Callable[[str], None]
TaskFn = Callable[[Report], Any]


class TaskBusyError(RuntimeError):
    """已有任务在排队或运行。"""


@dataclass
class TaskStatus:
    id: str
    task_key: str
    task: str
    status: str = "queued"  # queued | running | done | failed
    started_at: str | None = None
    finished_at: str | None = None
    detail: str | None = None
    result: Any = None
    error: str | None = None


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class TaskRunner:
    def __init__(self, history: int = 100) -> None:
        self._lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue()
        self._tasks: dict[str, TaskStatus] = {}
        self._order: deque[str] = deque(maxlen=history)
        # 成功槽位不随近期历史淘汰；快照 key 太多，不记录。
        self._success: dict[str, str] = {}
        # 失败/提交后的冷却时间（monotonic），避免失败任务每秒重试。
        self._last_attempt: dict[str, float] = {}
        self._worker = threading.Thread(target=self._work, name="task-runner", daemon=True)
        self._worker.start()

    def submit(self, task_key: str, task: str, fn: TaskFn) -> TaskStatus:
        with self._lock:
            if any(item.status in ("queued", "running") for item in self._tasks.values()):
                raise TaskBusyError("已有任务在运行")
            status = TaskStatus(id=uuid.uuid4().hex[:12], task_key=task_key, task=task)
            self._tasks[status.id] = status
            self._order.append(status.id)
            if not task_key.startswith("snapshot:"):
                self._last_attempt[task_key] = time.monotonic()
            self._forget_old_unlocked()
        self._queue.put((status.id, fn))
        return status

    def get(self, task_id: str) -> TaskStatus | None:
        with self._lock:
            return self._tasks.get(task_id)

    def was_successful(self, task_key: str) -> bool:
        with self._lock:
            return task_key in self._success

    def can_retry(self, task_key: str, cooldown_sec: float) -> bool:
        """失败/上次尝试后至少等 cooldown_sec 再重试。"""
        with self._lock:
            last = self._last_attempt.get(task_key)
            return last is None or time.monotonic() - last >= cooldown_sec

    def is_active(self, key_prefix: str | None = None) -> bool:
        with self._lock:
            for item in self._tasks.values():
                if item.status not in ("queued", "running"):
                    continue
                if key_prefix is None or item.task_key.startswith(key_prefix):
                    return True
            return False

    def status(self) -> dict[str, Any]:
        with self._lock:
            active = next(
                (item for item in self._tasks.values() if item.status in ("queued", "running")),
                None,
            )
            recent = [asdict(self._tasks[task_id]) for task_id in reversed(self._order) if task_id in self._tasks]
        return {
            "active": asdict(active) if active else None,
            "recent": recent[:50],
        }

    def stop(self) -> None:
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(timeout=5)

    # ------------------------------------------------------------------ worker
    def _work(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            task_id, fn = item
            with self._lock:
                status = self._tasks[task_id]
                status.status = "running"
                status.started_at = _stamp()
            try:
                result = fn(lambda detail, task_id=task_id: self._report(task_id, detail))
            except Exception as exc:  # noqa: BLE001 - 任务失败要记录并继续
                with self._lock:
                    status.status = "failed"
                    status.error = f"{type(exc).__name__}: {exc}"
            else:
                with self._lock:
                    status.status = "done"
                    status.result = result
                    status.finished_at = _stamp()
                    if not status.task_key.startswith("snapshot:"):
                        self._success[status.task_key] = status.finished_at
            finally:
                with self._lock:
                    status.finished_at = status.finished_at or _stamp()
                self._persist(status)

    def _report(self, task_id: str, detail: str) -> None:
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].detail = detail

    def _forget_old_unlocked(self) -> None:
        keep = set(self._order)
        for task_id in list(self._tasks):
            if task_id not in keep and self._tasks[task_id].status not in ("queued", "running"):
                self._tasks.pop(task_id, None)

    def _persist(self, status: TaskStatus) -> None:
        try:
            conn = get_conn()
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO ops_task_run "
                    "(id, task_key, task, status, started_at, finished_at, detail, result_json, error) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        status.id,
                        status.task_key,
                        status.task,
                        status.status,
                        status.started_at,
                        status.finished_at,
                        status.detail,
                        json.dumps(status.result, ensure_ascii=False, default=str)
                        if status.result is not None
                        else None,
                        status.error,
                    ),
                )
        except sqlite3.Error:
            # 运维表尚未建好时不影响任务本身。
            pass
