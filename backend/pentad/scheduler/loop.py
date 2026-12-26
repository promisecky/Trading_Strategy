"""调度线程：每 1 秒醒一次，把到期任务提交给 TaskRunner。

调度器自己不执行金融任务，也不直接写库。
"""

from __future__ import annotations

import threading
from datetime import datetime

from pentad.application.runtime.tasks import TaskBusyError
from pentad.core.config import ENABLE_SCHEDULER
from pentad.core.filelock import FileLockHandle, acquire_scheduler_lock
from pentad.scheduler.plan import SchedulerApp, due_jobs

TICK_SEC = 1

_STOP = threading.Event()
_LOCK = threading.Lock()
_THREAD: threading.Thread | None = None
_LOCK_HANDLE: FileLockHandle | None = None
_LAST_SNAPSHOT_AT: datetime | None = None
_LAST_ERROR: str | None = None


def start(app: SchedulerApp) -> bool:
    """启动调度线程；关闭 flag 或拿不到跨进程锁时返回 False。"""
    global _THREAD, _LOCK_HANDLE
    if not ENABLE_SCHEDULER:
        return False
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return True
        _LOCK_HANDLE = acquire_scheduler_lock()
        if _LOCK_HANDLE is None:
            return False
        _STOP.clear()
        _THREAD = threading.Thread(target=_loop, args=(app,), name="scheduler", daemon=True)
        _THREAD.start()
    return True


def stop() -> None:
    global _THREAD, _LOCK_HANDLE
    _STOP.set()
    if _THREAD is not None:
        _THREAD.join(timeout=5)
    with _LOCK:
        if _LOCK_HANDLE is not None:
            _LOCK_HANDLE.release()
            _LOCK_HANDLE = None
        _THREAD = None


def status() -> dict:
    return {
        "enabled": ENABLE_SCHEDULER,
        "started": _THREAD is not None and _THREAD.is_alive(),
        "lock_held": _LOCK_HANDLE is not None,
        "last_snapshot_at": _LAST_SNAPSHOT_AT.strftime("%Y-%m-%d %H:%M:%S")
        if _LAST_SNAPSHOT_AT
        else None,
        "last_error": _LAST_ERROR,
    }


def _loop(app: SchedulerApp) -> None:
    global _LAST_SNAPSHOT_AT, _LAST_ERROR
    while not _STOP.wait(TICK_SEC):
        now = datetime.now()
        try:
            jobs = due_jobs(app, now, _LAST_SNAPSHOT_AT)
        except Exception as exc:  # noqa: BLE001 - 调度线程不能因单次异常退出
            _LAST_ERROR = f"{type(exc).__name__}: {exc}"
            continue
        for job in jobs:
            try:
                app.tasks.submit(job.key, job.task, job.fn)
            except TaskBusyError:
                break
            except Exception as exc:  # noqa: BLE001
                _LAST_ERROR = f"{type(exc).__name__}: {exc}"
                break
            if job.key.startswith("snapshot:"):
                _LAST_SNAPSHOT_AT = now
