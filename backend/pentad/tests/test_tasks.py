"""TaskRunner：单任务串行、成功水位、忙时拒绝。"""

from __future__ import annotations

import threading
import time

from pentad.application.runtime.tasks import TaskBusyError, TaskRunner
from pentad.composition import ensure_schemas


def test_task_runner_runs_one_task_and_remembers_success():
    ensure_schemas()
    runner = TaskRunner()
    started = threading.Event()
    release = threading.Event()

    def blocking(report):
        report("running")
        started.set()
        release.wait(2)
        return {"ok": True}

    try:
        task = runner.submit("test:1", "测试任务", blocking)
        assert started.wait(1)

        try:
            runner.submit("test:2", "第二个任务", lambda report: None)
        except TaskBusyError:
            pass
        else:
            raise AssertionError("expected TaskBusyError")

        release.set()
        deadline = time.time() + 2
        while time.time() < deadline and runner.get(task.id).status != "done":
            time.sleep(0.01)

        assert runner.get(task.id).status == "done"
        assert runner.get(task.id).result == {"ok": True}
        assert runner.was_successful("test:1")
        assert not runner.is_active("test:")
    finally:
        release.set()
        runner.stop()
