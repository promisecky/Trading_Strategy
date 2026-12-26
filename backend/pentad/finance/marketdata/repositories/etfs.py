"""etfs 清单表 CRUD、生命周期状态与数据覆盖统计。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any

from pentad.core.db import get_conn

ETF_DELIST_GRACE_DAYS = 14  # 连续缺席成功清单快照的宽限期，避免临时停牌/抓取缺失误判
ETF_LIST_MIN_CODES = 100  # 过于残缺的清单不参与退市判定


def upsert_list(rows: list[dict], seen_at: str | None = None) -> int:
    """全量清单快照 upsert；返回新增数量。

    出现在清单中的标的置为在册并刷新 last_seen_at；消失在清单中的不在本次删除，
    由 mark_missing 在宽限期后标记退市，保留历史数据以便回测。
    """
    conn = get_conn()
    now = seen_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    before = {r["code"] for r in conn.execute("SELECT code FROM etfs")}
    with conn:
        conn.executemany(
            """
            INSERT INTO etfs
                (code, name, fund_type, list_date, track_index, status, last_seen_at, delisted_at, updated_at)
            VALUES
                (:code, :name, :fund_type, :list_date, :track_index, 'active', :now, NULL, :now)
            ON CONFLICT(code) DO UPDATE SET
                name=excluded.name,
                fund_type=COALESCE(excluded.fund_type, etfs.fund_type),
                status='active',
                last_seen_at=excluded.last_seen_at,
                delisted_at=NULL,
                updated_at=excluded.updated_at
            """,
            [
                {
                    "code": r["code"],
                    "name": r.get("name") or "",
                    "fund_type": r.get("fund_type"),
                    "list_date": r.get("list_date"),
                    "track_index": r.get("track_index"),
                    "now": now,
                }
                for r in rows
            ],
        )
    after = {r["code"] for r in conn.execute("SELECT code FROM etfs")}
    return len(after - before)


def mark_missing(
    seen_codes: set[str],
    now: str | None = None,
    grace_days: int = ETF_DELIST_GRACE_DAYS,
    min_codes: int = ETF_LIST_MIN_CODES,
) -> int:
    """把连续缺席成功清单的标的标记退市；返回本次新标记数量。

    只处理已经有过成功清单记录（last_seen_at 非空）的标的，避免旧库首次接入时
    把历史代码一次性误判；过于残缺的清单直接跳过。
    """
    if len(seen_codes) < min_codes:
        return 0
    conn = get_conn()
    stamp = now or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cutoff = (datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S") - timedelta(days=grace_days)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    stale = [
        str(row["code"])
        for row in conn.execute(
            "SELECT code FROM etfs WHERE status='active' AND last_seen_at IS NOT NULL AND last_seen_at < ?",
            (cutoff,),
        )
    ]
    missing = [code for code in stale if code not in seen_codes]
    if not missing:
        return 0
    with conn:
        conn.executemany(
            "UPDATE etfs SET status='delisted', delisted_at=?, updated_at=? WHERE code=? AND status='active'",
            [(stamp, stamp, code) for code in missing],
        )
    return len(missing)


def active_codes() -> list[str]:
    return [
        r["code"]
        for r in get_conn().execute("SELECT code FROM etfs WHERE status='active' ORDER BY code")
    ]


def all_codes() -> list[str]:
    return [r["code"] for r in get_conn().execute("SELECT code FROM etfs ORDER BY code")]


def backfill_list_dates() -> int:
    """用首根K线日期回填/纠正 etfs.list_date; 返回更新条数。

    数据已回填至上市首日, 首根K线是上市日的可靠近似; 仅当源头缺该标的首段历史时偏晚。
    """
    with get_conn() as conn:
        cur = conn.execute(
            """
            UPDATE etfs SET list_date = (SELECT MIN(date) FROM etf_daily d WHERE d.code = etfs.code)
            WHERE EXISTS (SELECT 1 FROM etf_daily d WHERE d.code = etfs.code)
              AND (list_date IS NULL
                   OR list_date > (SELECT MIN(date) FROM etf_daily d WHERE d.code = etfs.code))
            """
        )
        return cur.rowcount


def list_with_coverage() -> list[dict]:
    """清单 + 每只标的 K线/份额覆盖区间(供数据管理页全量选择器兼容使用)。"""
    conn = get_conn()
    return [
        {
            "code": row["code"],
            "name": row["name"],
            "fund_type": row["fund_type"],
            "status": row["status"],
            "last_seen_at": row["last_seen_at"],
            "delisted_at": row["delisted_at"],
            "daily_first": row["df"],
            "daily_last": row["dl"],
            "daily_rows": row["dn"],
            "shares_last": row["sl"],
            "shares_rows": row["sn"],
        }
        for row in conn.execute(
            """
            SELECT e.code, e.name, e.fund_type, e.status, e.last_seen_at, e.delisted_at,
                (SELECT MIN(date) FROM etf_daily d WHERE d.code = e.code) AS df,
                (SELECT MAX(date) FROM etf_daily d WHERE d.code = e.code) AS dl,
                (SELECT COUNT(*) FROM etf_daily d WHERE d.code = e.code) AS dn,
                (SELECT MAX(date) FROM etf_shares s WHERE s.code = e.code) AS sl,
                (SELECT COUNT(*) FROM etf_shares s WHERE s.code = e.code) AS sn
            FROM etfs e ORDER BY e.code
            """
        )
    ]


_COVERAGE_SORTS = {
    "code": "e.code",
    "daily_last": "COALESCE((SELECT MAX(date) FROM etf_daily d WHERE d.code=e.code), '')",
    "daily_rows": "(SELECT COUNT(*) FROM etf_daily d WHERE d.code=e.code)",
    "shares_rows": "(SELECT COUNT(*) FROM etf_shares s WHERE s.code=e.code)",
}
_COVERAGE_STATUSES = {"all", "daily", "noDaily", "noShares", "delisted"}


def _like_pattern(value: str) -> str:
    escaped = value.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def _coverage_where(status: str, q: str | None) -> tuple[str, list[Any]]:
    if status not in _COVERAGE_STATUSES:
        raise ValueError(f"status 不支持: {status}")
    clauses: list[str] = []
    params: list[Any] = []
    if status == "delisted":
        clauses.append("e.status = 'delisted'")
    elif status == "daily":
        clauses.append("EXISTS (SELECT 1 FROM etf_daily d WHERE d.code=e.code)")
    elif status == "noDaily":
        clauses.append("NOT EXISTS (SELECT 1 FROM etf_daily d WHERE d.code=e.code)")
    elif status == "noShares":
        clauses.append("NOT EXISTS (SELECT 1 FROM etf_shares s WHERE s.code=e.code)")
    if q and q.strip():
        pattern = _like_pattern(q.strip())
        clauses.append(
            "(LOWER(e.code) LIKE ? ESCAPE '!' OR LOWER(e.name) LIKE ? ESCAPE '!')"
        )
        params.extend([pattern, pattern])
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def _coverage_summary(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM etfs) AS total,
            (SELECT COUNT(*) FROM etfs WHERE status!='delisted') AS active,
            (SELECT COUNT(*) FROM etfs WHERE status='delisted') AS delisted,
            (SELECT COUNT(*) FROM etfs e
             WHERE EXISTS (SELECT 1 FROM etf_daily d WHERE d.code=e.code)) AS with_daily,
            (SELECT COUNT(*) FROM etfs e
             WHERE EXISTS (SELECT 1 FROM etf_shares s WHERE s.code=e.code)) AS with_shares,
            (SELECT COUNT(*) FROM etf_daily) AS daily_rows,
            (SELECT COUNT(*) FROM etf_shares) AS shares_rows
        """
    ).fetchone()
    return {
        "total": int(row[0] or 0),
        "active": int(row[1] or 0),
        "delisted": int(row[2] or 0),
        "with_daily": int(row[3] or 0),
        "with_shares": int(row[4] or 0),
        "daily_rows": int(row[5] or 0),
        "shares_rows": int(row[6] or 0),
    }


def list_coverage_page(
    *,
    status: str = "all",
    q: str | None = None,
    page: int = 1,
    page_size: int = 50,
    sort_by: str = "code",
    sort_order: str = "asc",
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """ETF 原始数据后端分页：过滤、搜索、排序后只返回当前页与全局统计。

    由数据字典页调用；避免前端一次拿全量清单后本地过滤分页。
    """
    if page < 1:
        raise ValueError("page 必须大于等于 1")
    if page_size < 1 or page_size > 200:
        raise ValueError("page_size 需在 1-200 之间")
    if sort_by not in _COVERAGE_SORTS:
        raise ValueError(f"sort_by 不支持: {sort_by}")
    if sort_order not in {"asc", "desc"}:
        raise ValueError(f"sort_order 不支持: {sort_order}")
    conn = conn or get_conn()
    where_sql, params = _coverage_where(status, q)
    total = int(
        conn.execute(f"SELECT COUNT(*) FROM etfs e{where_sql}", params).fetchone()[0] or 0
    )
    direction = "DESC" if sort_order == "desc" else "ASC"
    order_sql = (
        f"e.code {direction}"
        if sort_by == "code"
        else f"{_COVERAGE_SORTS[sort_by]} {direction}, e.code ASC"
    )
    rows = conn.execute(
        f"""
        SELECT e.code, e.name, e.fund_type, e.status, e.last_seen_at, e.delisted_at,
            (SELECT MIN(date) FROM etf_daily d WHERE d.code = e.code) AS df,
            (SELECT MAX(date) FROM etf_daily d WHERE d.code = e.code) AS dl,
            (SELECT COUNT(*) FROM etf_daily d WHERE d.code = e.code) AS dn,
            (SELECT MAX(date) FROM etf_shares s WHERE s.code = e.code) AS sl,
            (SELECT COUNT(*) FROM etf_shares s WHERE s.code = e.code) AS sn
        FROM etfs e{where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        (*params, page_size, (page - 1) * page_size),
    ).fetchall()
    return {
        "rows": [
            {
                "code": row["code"],
                "name": row["name"],
                "fund_type": row["fund_type"],
                "status": row["status"],
                "last_seen_at": row["last_seen_at"],
                "delisted_at": row["delisted_at"],
                "daily_first": row["df"],
                "daily_last": row["dl"],
                "daily_rows": row["dn"],
                "shares_last": row["sl"],
                "shares_rows": row["sn"],
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": _coverage_summary(conn),
    }


def active_missing_bar(day: str) -> list[str]:
    """当日还没有任何 K 线的在册标的。"""
    rows = get_conn().execute(
        "SELECT e.code FROM etfs e WHERE e.status='active' AND NOT EXISTS ("
        " SELECT 1 FROM etf_daily d WHERE d.code=e.code AND d.date=?"
        ") ORDER BY e.code",
        (day,),
    ).fetchall()
    return [str(row["code"]) for row in rows]
