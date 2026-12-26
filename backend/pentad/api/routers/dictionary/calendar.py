"""数据字典 · 交易日历：只读 trade_calendar，提供月/年视图。"""

from __future__ import annotations

import calendar as py_calendar
from datetime import date, datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from pentad.core.db import get_conn
from pentad.finance.allweather.engine.calendar import is_entry_node, is_rebalance_node
from pentad.finance.calendar.api import get_api as get_calendar_api

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


def _today() -> date:
    return datetime.now().date()


@router.get("/meta")
def calendar_meta() -> dict[str, Any]:
    """日历范围与最新交易日。"""
    coverage = get_calendar_api().coverage()
    return {
        "today": coverage.today,
        "first": coverage.first,
        "last": coverage.last,
        "days": coverage.days,
        "latest_trading_day": coverage.latest_trading_day,
    }


def _range_days(
    conn: Any, first: date, last: date, today: date
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """[first, last] 内逐日交易日/休市标记 + S6.4.0 网格资格；月/年视图共用。

    is_rebalance/is_entry 由引擎日历函数计算（与今日页、全天候共用同一 owner），
    仅交易日有值，休市日为 False。
    """
    all_dates = tuple(
        str(row[0])[:10]
        for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
    )
    date_set = set(all_dates)
    days: list[dict[str, Any]] = []
    cursor = first
    while cursor <= last:
        key = cursor.isoformat()
        trading = key in date_set
        days.append(
            {
                "date": key,
                "weekday": cursor.weekday(),
                "trading_day": trading,
                "future": key > today.isoformat(),
                "is_rebalance": bool(trading and is_rebalance_node(all_dates, key)),
                "is_entry": bool(trading and is_entry_node(all_dates, key)),
            }
        )
        cursor = date.fromordinal(cursor.toordinal() + 1)
    return days, {"trading_days": sum(1 for day in days if day["trading_day"])}


@router.get("/month")
def calendar_month(month: Optional[str] = None) -> dict[str, Any]:  # noqa: UP045
    """某自然月的逐日交易日/休市标记。"""
    conn = get_conn()
    today = _today()
    value = month or today.strftime("%Y-%m")
    try:
        year, mon = (int(part) for part in value.split("-"))
        first = date(year, mon, 1)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"invalid month: {value}") from exc
    if not 1 <= mon <= 12:
        raise HTTPException(status_code=400, detail=f"invalid month: {value}")
    last = date(year, mon, py_calendar.monthrange(year, mon)[1])
    days, summary = _range_days(conn, first, last, today)
    return {
        "month": f"{year:04d}-{mon:02d}",
        "year": year,
        "month_number": mon,
        "days": days,
        "summary": summary,
        "today": today.isoformat(),
    }


@router.get("/year")
def calendar_year(year: Optional[str] = None) -> dict[str, Any]:  # noqa: UP045
    """某自然年的逐日交易日/休市标记 + 12 个月交易日汇总。"""
    conn = get_conn()
    today = _today()
    value = year or str(today.year)
    try:
        year_num = int(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"invalid year: {value}") from exc
    if not 1900 <= year_num <= 2100:
        raise HTTPException(status_code=400, detail=f"invalid year: {value}")
    first = date(year_num, 1, 1)
    last = date(year_num, 12, 31)
    days, summary = _range_days(conn, first, last, today)
    months = []
    for mon in range(1, 13):
        month_days = [day for day in days if date.fromisoformat(day["date"]).month == mon]
        months.append(
            {
                "month": f"{year_num:04d}-{mon:02d}",
                "month_number": mon,
                "trading_days": sum(1 for day in month_days if day["trading_day"]),
            }
        )
    return {
        "year": year_num,
        "days": days,
        "months": months,
        "summary": summary,
        "today": today.isoformat(),
    }
