"""记录页只读读模型：全天候主序列、伴生策略序列与宏观四象限输入。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.core.db import get_conn
from pentad.finance.allweather_api import PEER_STRATEGIES, reason_text

_OVERVIEW_COLUMNS = (
    "date, state, state_before, regime, is_rebalance, reason, nav, day_return, "
    "segment_return, closed_segment_return, cash_weight, overlay_exposure_start, "
    "overlay_exposure, overlay_vol20, theme_risk_multiplier, positions_count, macro_date, "
    "breadth60, breadth_threshold, up_ratio_ma10, hs300_close, hs300_ma250, hs300_below_ma250, "
    "risk_condition, data_status, rule_version, qfq_revision"
)


def _date(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"invalid date: {value}") from exc


def _round(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


def _where(start_day: str | None, end_day: str | None) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if start_day:
        clauses.append("date >= ?")
        params.append(start_day)
    if end_day:
        clauses.append("date <= ?")
        params.append(end_day)
    return (f"WHERE {' AND '.join(clauses)}" if clauses else ""), params


def _build_items(rows: list[sqlite3.Row]) -> tuple[list[dict[str, Any]], float | None, float | None]:
    """按请求区间起点重算 drawdown / hs300_nav / hs300_drawdown，与前端缓存口径一致。"""
    first_nav = next((float(row["nav"]) for row in rows if row["nav"] is not None), None)
    first_hs300 = next(
        (float(row["hs300_close"]) for row in rows if row["hs300_close"] is not None), None
    )
    peak_nav: float | None = None
    peak_hs300: float | None = None
    items: list[dict[str, Any]] = []
    for row in rows:
        nav = float(row["nav"]) if row["nav"] is not None else None
        drawdown = None
        if nav is not None:
            peak_nav = nav if peak_nav is None else max(peak_nav, nav)
            drawdown = _round(nav / peak_nav - 1)
        hs300_close = float(row["hs300_close"]) if row["hs300_close"] is not None else None
        hs300_nav = None
        hs300_drawdown = None
        if hs300_close is not None and first_hs300:
            hs300_nav = _round(hs300_close / first_hs300)
            peak_hs300 = hs300_close if peak_hs300 is None else max(peak_hs300, hs300_close)
            hs300_drawdown = _round(hs300_close / peak_hs300 - 1)
        items.append(
            {
                "date": str(row["date"])[:10],
                "state": row["state"],
                "state_before": row["state_before"],
                "regime": row["regime"],
                "is_rebalance": bool(row["is_rebalance"]),
                "reason": row["reason"],
                "reason_text": reason_text(row["reason"]),
                "nav": nav,
                "day_return": row["day_return"],
                "segment_return": row["segment_return"],
                "closed_segment_return": row["closed_segment_return"],
                "drawdown": drawdown,
                "cash_weight": row["cash_weight"],
                "overlay_exposure_start": row["overlay_exposure_start"],
                "overlay_exposure": row["overlay_exposure"],
                "overlay_vol20": row["overlay_vol20"],
                "theme_risk_multiplier": row["theme_risk_multiplier"],
                "positions_count": int(row["positions_count"] or 0),
                "macro_date": str(row["macro_date"])[:10] if row["macro_date"] else None,
                "breadth60": row["breadth60"],
                "breadth_threshold": row["breadth_threshold"],
                "up_ratio_ma10": row["up_ratio_ma10"],
                "hs300_close": hs300_close,
                "hs300_ma250": row["hs300_ma250"],
                "hs300_below_ma250": (
                    None if row["hs300_below_ma250"] is None else bool(row["hs300_below_ma250"])
                ),
                "risk_condition": None if row["risk_condition"] is None else bool(row["risk_condition"]),
                "hs300_nav": hs300_nav,
                "hs300_drawdown": hs300_drawdown,
                "data_status": row["data_status"],
            }
        )
    return items, first_nav, first_hs300


def _attach_pnl(
    conn: sqlite3.Connection,
    items: list[dict[str, Any]],
    *,
    strategy: str | None = None,
) -> None:
    if not items:
        return
    if strategy is None:
        rows = conn.execute(
            "SELECT date, code, name, sleeve, weight_start, close_start, close_end, "
            " day_return, contribution, stale FROM allweather_pnl_daily "
            "WHERE date BETWEEN ? AND ? ORDER BY date, code",
            (items[0]["date"], items[-1]["date"]),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT date, code, name, sleeve, weight_start, close_start, close_end, "
            " day_return, contribution, stale FROM strategy_pnl_daily "
            "WHERE strategy=? AND date BETWEEN ? AND ? ORDER BY date, code",
            (strategy, items[0]["date"], items[-1]["date"]),
        ).fetchall()
    pnl_by_date: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        day = str(row["date"])[:10]
        pnl_by_date.setdefault(day, []).append(
            {
                "code": str(row["code"]),
                "name": row["name"],
                "sleeve": row["sleeve"],
                "weight_start": row["weight_start"],
                "close_start": row["close_start"],
                "close_end": row["close_end"],
                "day_return": row["day_return"],
                "contribution": row["contribution"],
                "stale": bool(row["stale"]),
            }
        )
    for item in items:
        item["pnl"] = pnl_by_date.get(item["date"], [])


def _peer_nav_by_date(conn: sqlite3.Connection, start: str, end: str) -> dict[str, dict[str, float]]:
    placeholders = ", ".join("?" for _ in PEER_STRATEGIES)
    try:
        rows = conn.execute(
            f"SELECT strategy, date, nav FROM strategy_state_daily "
            f"WHERE strategy IN ({placeholders}) AND date BETWEEN ? AND ?",
            (*PEER_STRATEGIES, start, end),
        ).fetchall()
    except sqlite3.Error:
        return {}
    out: dict[str, dict[str, float]] = {}
    for row in rows:
        if row["nav"] is None:
            continue
        out.setdefault(str(row["date"])[:10], {})[str(row["strategy"])] = float(row["nav"])
    return out


def overview(readers: Readers, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    """区间内全天候主序列，并附带同日各伴生策略净值供记录页多线对比。

    只读 allweather_state_daily / allweather_pnl_daily 与 strategy_state_daily；
    回撤和沪深300相对净值按请求区间起点在 Python 侧计算；无伴生策略数据时对应字段
    为 None（兼容旧库/旧测试）。不写任何表。
    """
    start_day = _date(start)
    end_day = _date(end)
    if start_day and end_day and start_day > end_day:
        raise ValueError("start must be <= end")
    where, params = _where(start_day, end_day)
    conn = get_conn()
    rows = conn.execute(
        f"SELECT {_OVERVIEW_COLUMNS} FROM allweather_state_daily {where} ORDER BY date",
        params,
    ).fetchall()
    items, first_nav, first_hs300 = _build_items(rows)
    if items:
        peer_nav = _peer_nav_by_date(conn, items[0]["date"], items[-1]["date"])
        for item in items:
            values = peer_nav.get(item["date"], {})
            for strategy in PEER_STRATEGIES:
                item[f"{strategy}_nav"] = values.get(strategy)
    _attach_pnl(conn, items)
    latest = rows[-1] if rows else None
    return {
        "start": items[0]["date"] if items else start_day,
        "end": items[-1]["date"] if items else end_day,
        "start_nav": first_nav,
        "start_hs300": first_hs300,
        "count": len(items),
        "rows": items,
        "meta": {
            "latest_date": str(latest["date"])[:10] if latest is not None else None,
            "rule_version": latest["rule_version"] if latest is not None else None,
            "qfq_revision": latest["qfq_revision"] if latest is not None else None,
            "history_revision": readers.allweather.history_revision(conn),
        },
    }


class RecordsQueries:
    """记录页只读读模型的注入式入口（`/api/records/*`）。

    输入：composition 注入的 `Readers`；输出 wire 与既有接口一致。
    失败降级：日期/策略非法抛 ValueError（router 折算 400）；空库返回空区间。
    实现落点：本模块 `overview/strategy_overview` 函数（同一套 SQL 读路径）。
    """

    def __init__(self, readers: Readers) -> None:
        self._readers = readers

    def overview(self, start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """全天候区间净值、回撤与宏观四象限输入（附带伴生策略净值）；只读。"""
        return overview(self._readers, start=start, end=end)

    def strategy_overview(
        self, strategy: str, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        """伴生策略区间日度序列与换仓区间数据；只读。"""
        return strategy_overview(self._readers, strategy, start=start, end=end)


def strategy_overview(
    readers: Readers,
    strategy: str,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """伴生策略（纯进攻 / 纯防守 / 牛攻熊空）区间日度序列，供记录页换仓区间 Tab 与日度弹窗使用。

    只读 strategy_state_daily / strategy_pnl_daily；返回结构与 overview 一致
    （rows 含 pnl），非法 strategy 抛 ValueError（路由转为 400）。
    """
    if strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown strategy: {strategy}")
    start_day = _date(start)
    end_day = _date(end)
    if start_day and end_day and start_day > end_day:
        raise ValueError("start must be <= end")
    clauses = ["strategy = ?"]
    params: list[Any] = [strategy]
    if start_day:
        clauses.append("date >= ?")
        params.append(start_day)
    if end_day:
        clauses.append("date <= ?")
        params.append(end_day)
    conn = get_conn()
    rows = conn.execute(
        f"SELECT {_OVERVIEW_COLUMNS} FROM strategy_state_daily "
        f"WHERE {' AND '.join(clauses)} ORDER BY date",
        params,
    ).fetchall()
    items, first_nav, first_hs300 = _build_items(rows)
    _attach_pnl(conn, items, strategy=strategy)
    latest = rows[-1] if rows else None
    return {
        "start": items[0]["date"] if items else start_day,
        "end": items[-1]["date"] if items else end_day,
        "start_nav": first_nav,
        "start_hs300": first_hs300,
        "count": len(items),
        "rows": items,
        "meta": {
            "latest_date": str(latest["date"])[:10] if latest is not None else None,
            "rule_version": latest["rule_version"] if latest is not None else None,
            "qfq_revision": latest["qfq_revision"] if latest is not None else None,
            "history_revision": readers.allweather.history_revision(conn),
        },
    }
