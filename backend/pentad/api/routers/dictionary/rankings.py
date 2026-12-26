"""运维 · 每日排名：分页查询 L4 事实表，并给出覆盖/新鲜度观测。

页面只读 `ranking_daily`（不重算排名）；每一行带 `shares_through`、`qfq_revision`、
`rule_version`、`generated_at`，便于回溯到当时的输入边界。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from pentad.core.contracts import MIN_RANK_SAMPLE
from pentad.core.db import get_conn
from pentad.finance.rankings import factors as factor_cache

router = APIRouter(prefix="/api/rankings", tags=["rankings"])

STRATEGIES = ("attack", "defense")
MAX_PAGE_SIZE = 200


def _strategy(value: str) -> str:
    sid = (value or "").strip()
    if sid not in STRATEGIES:
        raise HTTPException(status_code=400, detail=f"unknown strategy: {value}")
    return sid


def _date(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid date: {value}") from exc


def _latest_date(conn: sqlite3.Connection, strategy: str) -> str | None:
    """最近一次可用排名日: 优先读运行槽位, 旧库回退明细表。"""
    row = conn.execute(
        "SELECT MAX(signal_date) FROM ranking_run WHERE strategy=? AND status IN ('ok','empty')",
        (strategy,),
    ).fetchone()
    if row and row[0]:
        return str(row[0])[:10]
    row = conn.execute(
        "SELECT MAX(signal_date) FROM ranking_daily WHERE strategy=?", (strategy,)
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _latest_daily_date(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _usable_days(conn: sqlite3.Connection, strategy: str) -> tuple[set[str], set[str], set[str]]:
    """可用日 = 运行 ok/empty ∪ 没有运行槽位的旧明细日; 失败日单独返回。"""
    usable = {
        str(row[0])[:10]
        for row in conn.execute(
            "SELECT signal_date FROM ranking_run WHERE strategy=? AND status IN ('ok','empty') "
            "UNION SELECT r.signal_date FROM ranking_daily r WHERE r.strategy=? AND NOT EXISTS "
            "(SELECT 1 FROM ranking_run q WHERE q.strategy=r.strategy AND q.signal_date=r.signal_date)",
            (strategy, strategy),
        )
    }
    failed = {
        str(row[0])[:10]
        for row in conn.execute(
            "SELECT signal_date FROM ranking_run WHERE strategy=? AND status='failed'",
            (strategy,),
        )
    }
    empty = {
        str(row[0])[:10]
        for row in conn.execute(
            "SELECT signal_date FROM ranking_run WHERE strategy=? AND status='empty'",
            (strategy,),
        )
    }
    return usable, failed, empty


@router.get("/meta")
def ranking_meta(strategy: str = "attack") -> dict[str, Any]:
    """排名事实的覆盖与新鲜度（页面顶部观测条）。

    覆盖以 `ranking_run` 槽位为准: 已计算但 0 行的日期算“空候选日”, 不算缺失;
    失败日单独计数; 只有完全没有运行记录（也没有旧明细）的日期才是“未计算”。
    """
    conn = get_conn()
    sid = _strategy(strategy)
    rows_total = int(
        conn.execute(
            "SELECT COUNT(*) FROM ranking_daily WHERE strategy=?", (sid,)
        ).fetchone()[0]
    )
    usable, failed, empty = _usable_days(conn, sid)
    recorded = usable | failed
    expected = missing = 0
    if recorded:
        first_r, last_r = min(recorded), max(recorded)
        expected = int(
            conn.execute(
                "SELECT COUNT(*) FROM (SELECT DISTINCT date FROM etf_daily "
                "WHERE date BETWEEN ? AND ?) d",
                (first_r, last_r),
            ).fetchone()[0]
        )
        missing = len(
            {
                str(row[0])[:10]
                for row in conn.execute(
                    "SELECT DISTINCT date FROM etf_daily WHERE date BETWEEN ? AND ?",
                    (first_r, last_r),
                )
            }
            - recorded
        )
    first = min(usable) if usable else None
    last_date = max(usable) if usable else None

    latest_day: dict[str, Any] | None = None
    if last_date:
        run = conn.execute(
            "SELECT signal_date, status, rows_total, universe, shares_through, qfq_revision, "
            "rule_version, data_through, duration_ms, error, generated_at FROM ranking_run "
            "WHERE strategy=? AND signal_date=?",
            (sid, last_date),
        ).fetchone()
        if run:
            latest_day = {
                "signal_date": run["signal_date"],
                "rows": int(run["rows_total"]),
                "status": run["status"],
                "universe": run["universe"],
                "duration_ms": run["duration_ms"],
                "error": run["error"],
                "generated_at": run["generated_at"],
                "qfq_revision": run["qfq_revision"],
                "shares_through": run["shares_through"],
                "rule_versions": [run["rule_version"]] if run["rule_version"] else [],
            }
        else:
            info = conn.execute(
                "SELECT MAX(generated_at), MAX(qfq_revision), MIN(shares_through), MAX(shares_through), "
                "GROUP_CONCAT(DISTINCT rule_version) FROM ranking_daily "
                "WHERE strategy=? AND signal_date=?",
                (sid, last_date),
            ).fetchone()
            latest_day = {
                "signal_date": last_date,
                "rows": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM ranking_daily WHERE strategy=? AND signal_date=? "
                        "AND rank IS NOT NULL",
                        (sid, last_date),
                    ).fetchone()[0]
                ),
                "status": None,
                "generated_at": info[0],
                "qfq_revision": info[1],
                "shares_through": info[2] if info[2] == info[3] else None,
                "rule_versions": (info[4] or "").split(",") if info[4] else [],
            }
    latest_daily = _latest_daily_date(conn)
    return {
        "strategy": sid,
        "rows": rows_total,
        "days": len(usable),
        "first_date": first,
        "last_date": last_date,
        "expected_days": expected,
        "missing_days": missing,
        "empty_days": len(empty),
        "failed_days": len(failed - usable),
        "latest_daily_date": latest_daily,
        "stale": bool(last_date and latest_daily and last_date < latest_daily),
        "latest_day": latest_day,
    }


@router.get("/days")
def ranking_days(strategy: str = "attack", limit: int = 120, offset: int = 0) -> dict[str, Any]:
    """可选日期列表（最新在前），带每日候选数与生成时间。"""
    conn = get_conn()
    sid = _strategy(strategy)
    limit = max(1, min(limit, 5000))
    offset = max(0, offset)
    total = int(
        conn.execute(
            "SELECT COUNT(DISTINCT signal_date) FROM ranking_daily WHERE strategy=?", (sid,)
        ).fetchone()[0]
    )
    rows = conn.execute(
        "SELECT signal_date, COUNT(*) AS rows, MIN(rank) AS best, MAX(rank) AS worst, "
        "MAX(generated_at) AS generated_at FROM ranking_daily "
        "WHERE strategy=? AND rank IS NOT NULL GROUP BY signal_date "
        "ORDER BY signal_date DESC LIMIT ? OFFSET ?",
        (sid, limit, offset),
    ).fetchall()
    return {
        "strategy": sid,
        "total": total,
        "limit": limit,
        "offset": offset,
        "days": [dict(row) for row in rows],
    }


@router.get("/factors")
def ranking_factors(
    strategy: str = "attack",
    date: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """某日展开行所需的因子明细（读模型缓存；首次构建会现算该日）。"""
    conn = get_conn()
    sid = _strategy(strategy)
    day = _date(date)
    if not day:
        raise HTTPException(status_code=400, detail="date 必填")
    data = factor_cache.get(conn, sid, day)
    if data is None:
        raise HTTPException(
            status_code=404,
            detail="因子明细尚未构建，请先运行盘后确认或全量重建",
        )
    return data


@router.get("/runs")
def ranking_runs(
    strategy: str = "attack",
    page: int = 1,
    page_size: int = 50,
    status: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """日期槽位列表：每个交易日一行（含空候选/失败）；旧库回退没有槽位的明细日。"""
    conn = get_conn()
    sid = _strategy(strategy)
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    wanted = (status or "").strip()
    if wanted and wanted not in ("ok", "empty", "failed"):
        raise HTTPException(status_code=400, detail=f"unknown status: {status}")

    rows: dict[str, dict[str, Any]] = {}
    for run in conn.execute(
        "SELECT signal_date, status, rows_total, universe, shares_through, qfq_revision, "
        "rule_version, data_through, duration_ms, error, generated_at FROM ranking_run "
        "WHERE strategy=? ORDER BY signal_date DESC",
        (sid,),
    ):
        item = dict(run)
        item["signal_date"] = str(item["signal_date"])[:10]
        rows[item["signal_date"]] = item
    # 历史 ranking_daily 可能早于 ranking_run 槽位表；按日聚合补一个只读槽位，不伪装成新计算。
    for fallback in conn.execute(
        "SELECT d.signal_date, d.rows_total, d.generated_at, d.qfq_revision, "
        "d.shares_through, d.rule_version FROM ("
        " SELECT signal_date, COUNT(*) rows_total, MAX(generated_at) generated_at, "
        " MAX(qfq_revision) qfq_revision, MAX(shares_through) shares_through, "
        " MAX(rule_version) rule_version FROM ranking_daily WHERE strategy=? GROUP BY signal_date"
        ") d WHERE NOT EXISTS (SELECT 1 FROM ranking_run q WHERE q.strategy=? AND q.signal_date=d.signal_date)",
        (sid, sid),
    ):
        day = str(fallback["signal_date"])[:10]
        rows[day] = {
            "signal_date": day,
            "status": "ok",
            "rows_total": int(fallback["rows_total"]),
            "universe": None,
            "shares_through": fallback["shares_through"],
            "qfq_revision": fallback["qfq_revision"],
            "rule_version": fallback["rule_version"],
            "data_through": day,
            "duration_ms": None,
            "error": None,
            "generated_at": fallback["generated_at"],
        }
    items = sorted(rows.values(), key=lambda item: item["signal_date"], reverse=True)
    if wanted:
        items = [item for item in items if item["status"] == wanted]
    total = len(items)
    start = (page - 1) * page_size
    return {
        "strategy": sid,
        "page": page,
        "page_size": page_size,
        "total": total,
        "rows": items[start : start + page_size],
    }


@router.get("")
def ranking_page(
    date: Optional[str] = None,  # noqa: UP045
    strategy: str = "attack",
    page: int = 1,
    page_size: int = 50,
    q: Optional[str] = None,  # noqa: UP045
) -> dict[str, Any]:
    """某日 TOP 排名分页；默认取该策略最新事实日。"""
    conn = get_conn()
    sid = _strategy(strategy)
    day = _date(date) or _latest_date(conn, sid)
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    if not day:
        return {
            "strategy": sid,
            "date": None,
            "page": page,
            "page_size": page_size,
            "total": 0,
            "rows": [],
            "latest_date": None,
        }

    clauses = ["r.strategy = ?", "r.signal_date = ?", "r.rank IS NOT NULL"]
    params: list[Any] = [sid, day]
    keyword = (q or "").strip()
    if keyword:
        clauses.append("(r.code LIKE ? OR e.name LIKE ?)")
        like = f"%{keyword}%"
        params.extend([like, like])
    where = " AND ".join(clauses)
    total = int(
        conn.execute(
            f"SELECT COUNT(*) FROM ranking_daily r LEFT JOIN etfs e ON e.code = r.code WHERE {where}",
            params,
        ).fetchone()[0]
    )
    rows = conn.execute(
        "SELECT r.rank, r.code, e.name, r.score, r.status, r.in_pool, r.shares_through, "
        "r.qfq_revision, r.rule_version, r.generated_at "
        f"FROM ranking_daily r LEFT JOIN etfs e ON e.code = r.code WHERE {where} "
        "ORDER BY r.rank ASC LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    run = conn.execute(
        "SELECT status, rows_total, universe, generated_at, qfq_revision, shares_through, "
        "rule_version, duration_ms, error FROM ranking_run "
        "WHERE strategy=? AND signal_date=?",
        (sid, day),
    ).fetchone()
    if run:
        coverage = {
            "status": run["status"],
            "generated_at": run["generated_at"],
            "qfq_revision": run["qfq_revision"],
            "shares_through": run["shares_through"],
            "rule_versions": [run["rule_version"]] if run["rule_version"] else [],
            "pool_size": int(run["rows_total"]),
            "universe": run["universe"],
            "duration_ms": run["duration_ms"],
            "error": run["error"],
        }
    else:
        info = conn.execute(
            "SELECT MAX(generated_at), MAX(qfq_revision), MIN(shares_through), MAX(shares_through), "
            "GROUP_CONCAT(DISTINCT rule_version) FROM ranking_daily "
            "WHERE strategy=? AND signal_date=?",
            (sid, day),
        ).fetchone()
        coverage = {
            "status": None,
            "generated_at": info[0],
            "qfq_revision": info[1],
            "shares_through": info[2] if info[2] == info[3] else None,
            "rule_versions": (info[4] or "").split(",") if info[4] else [],
            "pool_size": int(
                conn.execute(
                    "SELECT COUNT(*) FROM ranking_daily WHERE strategy=? AND signal_date=? "
                    "AND rank IS NOT NULL",
                    (sid, day),
                ).fetchone()[0]
            ),
        }
    pool_size = int(coverage["pool_size"] or 0)
    score_basis = "neutral" if sid == "attack" and pool_size < MIN_RANK_SAMPLE else "rank"
    return {
        "strategy": sid,
        "date": day,
        "page": page,
        "page_size": page_size,
        "total": total,
        "rows": [dict(row) for row in rows],
        "latest_date": _latest_date(conn, sid),
        "coverage": {
            **coverage,
            "pool_size": pool_size,
            "min_sample": MIN_RANK_SAMPLE if sid == "attack" else None,
            "score_basis": score_basis,
        },
    }
