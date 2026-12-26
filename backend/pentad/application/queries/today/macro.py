"""今日宏观 section：盘中实时采样优先，缺失时回退最近正式宏观事实。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.today.common import _now, _today
from pentad.core.db import get_conn
from pentad.finance.today.sampling import intraday
from pentad.finance.today.view import settled


def macro(now: datetime | None = None) -> dict[str, Any]:
    moment = _now(now)
    today = _today(moment)
    conn = get_conn()
    settled_day = settled.latest_macro_day(conn)
    # 当日正式事实一旦落库，就优先于盘中快照；盘中只使用尚未结算的采样。
    if settled_day == today:
        data = settled.market(conn, today)
        return {
            "source": "settled",
            "as_of": data.get("as_of"),
            "data": data,
        }
    snapshot = intraday.snapshot(conn, now=moment, read_only=True)
    if str(snapshot.get("trade_date") or "")[:10] == today and (
        bool(snapshot.get("points")) or snapshot.get("breadth60") is not None
    ):
        return {
            "source": "intraday",
            "as_of": snapshot.get("quote_as_of") or snapshot.get("as_of"),
            "data": snapshot,
        }
    data = settled.market(conn, settled_day) if settled_day else settled.empty_market(today)
    return {
        "source": "carried" if settled_day else "missing",
        "as_of": data.get("as_of"),
        "data": data,
    }
