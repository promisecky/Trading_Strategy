"""组合行情按北京时间巡检，启动恢复落后批次。所有入口走同一互斥、校验与冷却。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from portfolio.v10 import service
from portfolio.v10.analysis.inputs import CHINA

LOG = logging.getLogger(__name__)
HOURS = "8,16,19,21,23"
MINUTE = 50
STATUS: dict = {}


def update() -> dict:
    now = datetime.now(CHINA).isoformat(timespec="seconds")
    try:
        result = service.refresh()
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) and len(str(exc)) < 90 else "行情源或校验异常，保留原记录"
        STATUS.update(at=now, message=message, failed=True)
        LOG.warning("组合巡检失败 %s", message)
        raise
    STATUS.update(at=now, message=result["message"], failed=False)
    return result


def scheduled() -> dict:
    days, _, _ = service._context()
    if datetime.now(CHINA).date().isoformat() not in days:
        return {"message": "无交易日记录，跳过"}
    return update()


def job(progress: Callable[[int, int, str], None]) -> dict:
    progress(0, 1, "校验策略日历与数据")
    result = update()
    progress(1, 1, result["message"])
    return result
