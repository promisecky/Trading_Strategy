"""今日页时间状态 section：时段、行情模式、正式/快照日期与采样状态。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.today.common import _now, _today
from pentad.core.db import get_conn
from pentad.finance.allweather.api import get_api as get_allweather_api
from pentad.finance.calendar.api import get_api as get_calendar_api
from pentad.finance.today.data import repo as today_repo
from pentad.finance.today.sampling import intraday
from pentad.finance.today.view import settled


def _session(moment: datetime, trading_day: bool) -> str:
    if not trading_day:
        return "non_trading"
    hm = (moment.hour, moment.minute)
    if hm < (9, 15):
        return "pre_open"
    if (9, 15) <= hm < (11, 30):
        return "open"
    if (11, 30) <= hm < (13, 0):
        return "lunch"
    if (13, 0) <= hm < (15, 0):
        return "open"
    return "closed"


def _latest_fact_day(conn: Any) -> str | None:
    return settled.latest_ranking_day(conn) or settled.latest_macro_day(conn)


def status(now: datetime | None = None) -> dict[str, Any]:
    moment = _now(now)
    today = _today(moment)
    calendar = get_calendar_api()
    trading_day = calendar.is_trading_day(today)
    conn = get_conn()
    snapshot = intraday.snapshot(conn, now=moment, read_only=True)
    snapshot_today = str(snapshot.get("trade_date") or "")[:10] == today
    snapshot_ready = snapshot_today and (
        bool(snapshot.get("points")) or snapshot.get("breadth60") is not None
    )
    official = get_allweather_api().latest_official(today)
    official_date = (official or {}).get("date")
    data_date = _latest_fact_day(conn) or official_date
    session = _session(moment, trading_day)
    settlement_pending = bool(
        trading_day and session == "closed" and (official_date is None or official_date < today)
    )
    if official_date == today:
        mode = "settled"
    elif trading_day and session in {"open", "lunch"} and snapshot_ready:
        mode = "intraday"
    elif settlement_pending:
        mode = "pending_settlement"
    else:
        mode = "carried"

    return {
        "server_now": moment.strftime("%Y-%m-%d %H:%M:%S"),
        "today": today,
        "is_trading_day": trading_day,
        "session": session,
        "mode": mode,
        "official_date": official_date,
        "data_date": data_date,
        "snapshot_date": today if snapshot_ready else None,
        "snapshot_at": (snapshot.get("quote_as_of") or snapshot.get("as_of")) if snapshot_ready else None,
        "settlement_pending": settlement_pending,
        "sampling_active": bool(snapshot.get("sampling_active")),
        "is_trading": bool(snapshot.get("is_trading")),
        "next_sample_at_ms": snapshot.get("next_sample_at_ms"),
        "sample_interval_sec": snapshot.get("sample_interval_sec"),
        "ranking_interval_sec": today_repo.RANKING_INTERVAL_SEC,
        "retention_days": today_repo.RETENTION_DAYS,
    }
