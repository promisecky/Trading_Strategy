"""今日宏观 section：盘中实时采样优先，缺失时回退最近正式宏观事实。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.application.queries.today.common import _now, _today
from pentad.core.db import get_conn


def macro(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """今日宏观 section；依赖来自注入的 `Readers`（只读）。"""
    moment = _now(now)
    today = _today(moment)
    conn = get_conn()
    reader = readers.today
    settled_day = reader.latest_macro_day(conn)
    # 当日正式事实一旦落库，就优先于盘中快照；盘中只使用尚未结算的采样。
    if settled_day == today:
        data = reader.settled_market(conn, today)
        return {
            "source": "settled",
            "as_of": data.get("as_of"),
            "data": data,
        }
    snapshot = reader.intraday_snapshot(conn, now=moment)
    if str(snapshot.get("trade_date") or "")[:10] == today and (
        bool(snapshot.get("points")) or snapshot.get("breadth60") is not None
    ):
        return {
            "source": "intraday",
            "as_of": snapshot.get("quote_as_of") or snapshot.get("as_of"),
            "data": snapshot,
        }
    data = reader.settled_market(conn, settled_day) if settled_day else reader.empty_market(today)
    return {
        "source": "carried" if settled_day else "missing",
        "as_of": data.get("as_of"),
        "data": data,
    }
