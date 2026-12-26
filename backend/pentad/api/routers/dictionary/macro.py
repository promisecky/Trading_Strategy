"""宏观总览：只读关键因子，不输出持仓/交易决策。

- 沪深300 OHLC + MA250 + breadth60 历史：来自 fact_macro_daily / index_daily；
- 当前 MA60 水位清单：复用 fact_macro_daily 同一权益 ETF 口径，计算每只 ETF 的
  close/MA60、偏离、1/5/20 日收益和主题；只作为热力图与观察清单。
"""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from pentad.core.config import DB_PATH
from pentad.core.db import get_conn
from pentad.finance.data import store as macro_store
from pentad.finance.macro import regime as macro_regime
from pentad.finance.macro import snapshot as macro_snapshot
from pentad.finance.macro.history import macro_history
from pentad.finance.macro.split_facts import SPLIT_FACT_WINDOW_DAYS

router = APIRouter(prefix="/api/macro", tags=["macro"])

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 60.0

def _latest_macro(conn: Any) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM fact_macro_daily ORDER BY signal_date DESC LIMIT 1").fetchone()
    return dict(row) if row else None







def _snapshot(conn: Any, macro: dict[str, Any]) -> dict[str, Any]:
    """只读物化快照；缺失时返回空结果，由盘后确认/重建负责物化。"""
    as_of = str(macro["signal_date"])[:10]
    snapshot = macro_snapshot.load_snapshot(conn, as_of, macro)
    if snapshot is not None:
        return snapshot
    return {
        "date": as_of,
        "value": macro.get("breadth60"),
        "computed_value": None,
        "threshold": macro.get("breadth_threshold"),
        "valid": 0,
        "above": 0,
        "below": 0,
        "ret1_valid": 0,
        "ret1_up": 0,
        "ret1_down": 0,
        "ret1_flat": 0,
        "ret1_up_ratio": None,
        "ret1_down_ratio": None,
        "ret1_flat_ratio": None,
        "median_ret1": None,
        "ret5_up_ratio": None,
        "ret20_up_ratio": None,
        "median_ret5": None,
        "median_ret20": None,
        "etfs": [],
        "themes": [],
        "available": False,
    }


def _day(value: Optional[str]) -> Optional[str]:  # noqa: UP045
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid date: {value}") from exc


@router.get("/daily")
def macro_daily(
    page: int = 1,
    page_size: int = 50,
    start: Optional[str] = None,  # noqa: UP045
    end: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """数据字典 · 宏观事实表分页：只读 fact_macro_daily，不重算。"""
    conn = get_conn()
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    start_day, end_day = _day(start), _day(end)
    clauses: list[str] = []
    params: list[Any] = []
    if start_day:
        clauses.append("signal_date >= ?")
        params.append(start_day)
    if end_day:
        clauses.append("signal_date <= ?")
        params.append(end_day)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(conn.execute(f"SELECT COUNT(*) FROM fact_macro_daily {where}", params).fetchone()[0])
    daily_where = where.replace("signal_date", "m.signal_date")
    rows = conn.execute(
        "SELECT m.signal_date, m.hs300_close, m.hs300_ma250, m.hs300_below_ma250, m.breadth60, "
        "m.breadth_threshold, m.risk_condition, m.ret1_valid, m.ret1_up, m.ret1_down, m.ret1_flat, "
        "m.ret1_up_ratio, m.ret1_down_ratio, m.ret1_flat_ratio, m.median_ret1, "
        "m.up_ratio_ma10, m.hs300_vol20, m.theme_share_growth20, m.generated_at, "
        "s.split_event_count, s.split_etf_count, s.split_ratio_max, "
        "s.split_event_count_20d, s.split_etf_count_20d, s.split_ratio_sum_20d, "
        "s.split_ratio_max_20d "
        "FROM fact_macro_daily m LEFT JOIN fact_macro_split_daily s "
        f"ON s.trade_date = m.signal_date {daily_where} "
        "ORDER BY m.signal_date DESC LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    coverage = conn.execute(
        "SELECT COUNT(*), MIN(signal_date), MAX(signal_date), MAX(generated_at) FROM fact_macro_daily"
    ).fetchone()
    latest_daily = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()[0]
    last = str(coverage[2])[:10] if coverage[2] else None
    latest = str(latest_daily)[:10] if latest_daily else None
    page_dates = [str(row["signal_date"])[:10] for row in rows]
    events_by_date: dict[str, list[dict[str, Any]]] = {}
    if page_dates:
        placeholders = ",".join("?" for _ in page_dates)
        try:
            event_rows = conn.execute(
                "SELECT trade_date, code, name, ratio FROM fact_macro_split_event "
                f"WHERE trade_date IN ({placeholders}) ORDER BY trade_date, code",
                page_dates,
            ).fetchall()
        except sqlite3.Error:
            event_rows = []
        for event in event_rows:
            events_by_date.setdefault(str(event["trade_date"])[:10], []).append(
                {
                    "code": str(event["code"]),
                    "name": event["name"],
                    "ratio": event["ratio"],
                }
            )
    data_rows = []
    for row in rows:
        item = dict(row)
        item["regime"] = macro_regime.macro_regime(
            item["hs300_below_ma250"], item["breadth60"], item["breadth_threshold"]
        )
        item["split_events"] = events_by_date.get(str(item["signal_date"])[:10], [])
        data_rows.append(item)
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "rows": data_rows,
        "coverage": {
            "rows": int(coverage[0]),
            "first_date": str(coverage[1])[:10] if coverage[1] else None,
            "last_date": last,
            "latest_generated_at": coverage[3],
            "latest_daily_date": latest,
            "stale": bool(last and latest and last < latest),
        },
    }


@router.get("/history")
def macro_history_series(
    start: Optional[str] = None,  # noqa: UP045
    end: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """宏观事实日线序列（只读 fact_macro_daily + 指数 OHLC，供图表分析）。"""
    conn = get_conn()
    start_day, end_day = _day(start), _day(end)
    rows = macro_history(conn, start=start_day, end=end_day)
    return {"rows": rows}


@router.get("/splits")
def macro_splits(
    start: Optional[str] = None,  # noqa: UP045
    end: Optional[str] = None,  # noqa: UP045
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """客观 ETF 份额拆分事实只读接口：日度汇总 + 当日事件明细（事实层，不含策略惩罚）。"""
    conn = get_conn()
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    start_day, end_day = _day(start), _day(end)
    rows = macro_store.list_macro_split_facts(conn, start=start_day, end=end_day)
    total = len(rows)
    start_idx = (page - 1) * page_size
    page_rows = rows[start_idx : start_idx + page_size]
    dates = [str(row["trade_date"])[:10] for row in page_rows]
    events_by_date: dict[str, list[dict[str, Any]]] = {}
    if dates:
        events = macro_store.list_macro_split_events(conn, start=min(dates), end=max(dates))
        for event in events:
            day = str(event["trade_date"])[:10]
            if day in dates:
                events_by_date.setdefault(day, []).append(
                    {"code": event["code"], "name": event["name"], "ratio": event["ratio"]}
                )
    for row in page_rows:
        row["split_events"] = events_by_date.get(str(row["trade_date"])[:10], [])
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "window_days": SPLIT_FACT_WINDOW_DAYS,
        "rows": page_rows,
    }


@router.get("/overview")
def overview() -> dict[str, Any]:
    """宏观总览：K线/MA250、breadth60、MA60 上方清单；不包含任何持仓或交易决策。"""
    conn = get_conn()
    macro = _latest_macro(conn)
    if macro is None:
        raise HTTPException(status_code=404, detail="尚无宏观快照，请先运行分析层回填")
    as_of = str(macro["signal_date"])[:10]
    key = f"{DB_PATH}:{as_of}"
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None and time.time() - hit[0] < _CACHE_TTL_SEC:
            return hit[1]
    data = {
        "as_of": as_of,
        "macro": macro,
        "history": macro_history(conn),
        "breadth": _snapshot(conn, macro),
    }
    with _CACHE_LOCK:
        _CACHE[key] = (time.time(), data)
    return data
