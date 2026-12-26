"""纯时间工具：服务端毫秒时钟与交易日时点。"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

SHANGHAI_TZ = timezone(timedelta(hours=8))


def now_ms(now: datetime | None = None) -> int:
    return int(time.time() * 1000) if now is None else int(now.timestamp() * 1000)


def at_ms(day: str, hour: int, minute: int) -> int:
    dt = datetime.strptime(day, "%Y-%m-%d").replace(
        hour=hour, minute=minute, second=0, microsecond=0, tzinfo=SHANGHAI_TZ
    )
    return int(dt.timestamp() * 1000)
