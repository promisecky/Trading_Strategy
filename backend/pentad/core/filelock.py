"""跨进程刷新锁：供外部数据写入链路串行化同一数据目录的写操作。"""

from __future__ import annotations

import fcntl
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pentad.core.config import HOME

LOCK_PATH = Path(HOME) / "refresh.lock"
SCHEDULER_LOCK_PATH = Path(HOME) / "scheduler.lock"


class FileLockHandle:
    def __init__(self, fd: int) -> None:
        self._fd = fd
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._released = True


def acquire_scheduler_lock() -> FileLockHandle | None:
    """一个数据目录只允许一个进程启动调度器；拿不到返回 None。"""
    SCHEDULER_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(SCHEDULER_LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return FileLockHandle(fd)


@contextmanager
def refresh_lock(timeout: float = 0.0) -> Iterator[bool]:
    """获取刷新锁；yield 是否成功。timeout<=0 表示立即返回，不等待。"""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o644)
    acquired = False
    deadline = time.monotonic() + max(0.0, timeout)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                if timeout <= 0 or time.monotonic() >= deadline:
                    break
                time.sleep(0.1)
        yield acquired
    finally:
        if acquired:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
