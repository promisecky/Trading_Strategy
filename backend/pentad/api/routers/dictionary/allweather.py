"""运维 · 数据字典 · 全天候日度：日期槽位 + 单日计算详情（只读）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

from pentad.application.queries.rebalance_events import rebalance_events
from pentad.composition import get_application
from pentad.core.db import get_conn
from pentad.finance.allweather_api import PEER_STRATEGIES, reason_text
from pentad.finance.rankings_api import CORE_ANCHOR

router = APIRouter(prefix="/api/allweather", tags=["allweather"])

STATUSES = {"ok", "degraded", "blocked", "missing"}


def _date(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid date: {value}") from exc


def _slot_range(conn: Any) -> tuple[str, str] | None:
    """覆盖区间：已计算从第一条 state 开始；未计算但事实齐全时从锚点开始。"""
    first_state = conn.execute("SELECT MIN(date) FROM allweather_state_daily").fetchone()[0]
    last_state = conn.execute("SELECT MAX(date) FROM allweather_state_daily").fetchone()[0]
    end = get_application().readers.allweather.latest_fact_date(conn) or last_state
    if not end:
        return None
    if first_state:
        start = str(first_state)[:10]
    else:
        row = conn.execute(
            "SELECT date FROM trade_calendar WHERE date >= ? ORDER BY date LIMIT 1",
            (CORE_ANCHOR,),
        ).fetchone()
        if row is None:
            return None
        start = str(row[0])[:10]
    if start > str(end)[:10]:
        return None
    return start, str(end)[:10]


def _filter_sql(status: str | None) -> tuple[str, list[Any]]:
    if status is None:
        return "", []
    if status == "missing":
        return " AND s.date IS NULL", []
    if status not in STATUSES:
        raise HTTPException(status_code=400, detail=f"unknown status: {status}")
    return " AND s.data_status=?", [status]


@router.get("/days")
def days(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    status: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """每个交易日一个槽位：是否已计算 + 组合状态摘要。"""
    conn = get_conn()
    bounds = _slot_range(conn)
    if bounds is None:
        return {
            "start": None,
            "end": None,
            "total": 0,
            "page": page,
            "page_size": page_size,
            "summary": {"days": 0, "computed": 0, "missing": 0, "ok": 0,
                        "degraded": 0, "blocked": 0, "rebalances": 0, "last_nav": None},
            "rows": [],
        }
    start, end = bounds
    where, params = _filter_sql(status)

    summary_row = conn.execute(
        "SELECT COUNT(*) total, "
        " SUM(CASE WHEN s.date IS NOT NULL THEN 1 ELSE 0 END) computed, "
        " SUM(CASE WHEN s.date IS NULL THEN 1 ELSE 0 END) missing, "
        " SUM(CASE WHEN s.data_status='ok' THEN 1 ELSE 0 END) ok, "
        " SUM(CASE WHEN s.data_status='degraded' THEN 1 ELSE 0 END) degraded, "
        " SUM(CASE WHEN s.data_status='blocked' THEN 1 ELSE 0 END) blocked, "
        " SUM(CASE WHEN s.is_rebalance=1 THEN 1 ELSE 0 END) rebalances "
        "FROM trade_calendar c LEFT JOIN allweather_state_daily s ON s.date=c.date "
        "WHERE c.date BETWEEN ? AND ?",
        (start, end),
    ).fetchone()
    latest = conn.execute(
        "SELECT date, nav, state, data_status FROM allweather_state_daily ORDER BY date DESC LIMIT 1"
    ).fetchone()
    total = conn.execute(
        "SELECT COUNT(*) FROM trade_calendar c LEFT JOIN allweather_state_daily s ON s.date=c.date "
        "WHERE c.date BETWEEN ? AND ?" + where,
        (start, end, *params),
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT c.date AS date, s.date AS computed_date, s.state_before, s.state, s.regime, "
        " s.is_due, s.is_rebalance, s.reason, s.last_rebalance_date, s.days_since_rebalance, "
        " s.nav, s.day_return, s.segment_return, s.closed_segment_return, s.cash_weight, "
        " s.overlay_exposure_start, s.overlay_exposure, s.overlay_vol20, "
        " s.theme_risk_multiplier, s.positions_count, s.data_status, s.data_note, s.created_at, "
        " (SELECT COUNT(*) FROM allweather_trade_ledger t WHERE t.date=c.date) AS trade_count "
        "FROM trade_calendar c LEFT JOIN allweather_state_daily s ON s.date=c.date "
        "WHERE c.date BETWEEN ? AND ?" + where + " ORDER BY c.date DESC LIMIT ? OFFSET ?",
        (start, end, *params, page_size, (page - 1) * page_size),
    ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["computed"] = item.pop("computed_date") is not None
        item["is_due"] = bool(item["is_due"]) if item["is_due"] is not None else None
        item["is_rebalance"] = (
            bool(item["is_rebalance"]) if item["is_rebalance"] is not None else None
        )
        item["status"] = item["data_status"] or ("ok" if item["computed"] else "missing")
        item["positions_count"] = int(item["positions_count"] or 0)
        item["trade_count"] = int(item["trade_count"] or 0)
        items.append(item)
    return {
        "start": start,
        "end": end,
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "summary": {
            "days": int(summary_row["total"] or 0),
            "computed": int(summary_row["computed"] or 0),
            "missing": int(summary_row["missing"] or 0),
            "ok": int(summary_row["ok"] or 0),
            "degraded": int(summary_row["degraded"] or 0),
            "blocked": int(summary_row["blocked"] or 0),
            "rebalances": int(summary_row["rebalances"] or 0),
            "latest_date": str(latest["date"])[:10] if latest else None,
            "last_nav": latest["nav"] if latest else None,
            "last_state": latest["state"] if latest else None,
            "latest_status": latest["data_status"] if latest else None,
        },
        "rows": items,
    }


@router.get("/rebalances")
def rebalances(
    start: Optional[str] = None,  # noqa: UP045
    end: Optional[str] = None,  # noqa: UP045
    limit: int = Query(60, ge=1, le=500),
) -> dict[str, Any]:
    """区间内实际换仓事件（日期/牛熊/状态转移/原因/进出标的），倒序。

    只读官方账本，供今日页月历翻月按需加载历史换仓标记与详情；
    更早/完整成交明细走 `/api/allweather/days/{date}` 或记录页。
    """
    events = rebalance_events(get_conn(), start=start, end=end, limit=limit)
    return {"count": len(events), "events": events}


@router.get("/days/{date}")
def day_detail(
    date: str,
    strategy: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """某交易日的完整计算详情：状态、收盘持仓、当日 PnL、交易。

    strategy 缺省为全天候；可传 pure_attack / pure_defense / attack_cash 读取伴生策略的
    同名日度记录，供记录页换仓区间 Tab 与日度弹窗使用。
    """
    day = _date(date)
    if strategy is not None and strategy not in PEER_STRATEGIES:
        raise HTTPException(status_code=400, detail=f"unknown strategy: {strategy}")
    conn = get_conn()
    if strategy is None:
        state = conn.execute(
            "SELECT * FROM allweather_state_daily WHERE date=?", (day,)
        ).fetchone()
        pos_table = "allweather_position_daily"
        pnl_table = "allweather_pnl_daily"
        trade_table = "allweather_trade_ledger"
        scope = ""
    else:
        state = conn.execute(
            "SELECT * FROM strategy_state_daily WHERE strategy=? AND date=?",
            (strategy, day),
        ).fetchone()
        pos_table = "strategy_position_daily"
        pnl_table = "strategy_pnl_daily"
        trade_table = "strategy_trade_ledger"
        scope = "strategy=? AND "
    if state is None:
        calendar = conn.execute(
            "SELECT 1 FROM trade_calendar WHERE date=?", (day,)
        ).fetchone()
        if calendar is None:
            raise HTTPException(status_code=404, detail=f"not a trading day: {day}")
        return {"date": day, "computed": False, "state": None,
                "positions": [], "pnl": [], "trades": []}
    item = dict(state)
    item["is_due"] = bool(item["is_due"])
    item["is_rebalance"] = bool(item["is_rebalance"])
    item["reason_text"] = reason_text(item["reason"])
    positions = [
        dict(row)
        for row in conn.execute(
            f"SELECT * FROM {pos_table} WHERE {scope}date=? ORDER BY weight DESC, code",
            (*((strategy,) if strategy is not None else ()), day),
        )
    ]
    pnl = [
        dict(row)
        for row in conn.execute(
            f"SELECT * FROM {pnl_table} WHERE {scope}date=? ORDER BY code",
            (*((strategy,) if strategy is not None else ()), day),
        )
    ]
    trades = [
        dict(row)
        for row in conn.execute(
            f"SELECT * FROM {trade_table} WHERE {scope}date=? ORDER BY seq",
            (*((strategy,) if strategy is not None else ()), day),
        )
    ]
    return {
        "date": day,
        "computed": True,
        "state": item,
        "positions": positions,
        "pnl": pnl,
        "trades": trades,
    }
