"""etf_shares 份额表写入、查询与份额跳变甄别结果(etf_share_scale)读写。"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from pentad.core.db import get_conn

SHARE_SCALE_REVISION_KEY = "share_scale_revision"


def share_scale_revision(conn=None) -> str:
    """当前份额折算甄别版本号；事件首次写入或结论变化时递增。"""
    target = conn or get_conn()
    try:
        row = target.execute("SELECT value FROM app_meta WHERE key=?", (SHARE_SCALE_REVISION_KEY,)).fetchone()
    except Exception:  # noqa: BLE001 - 最小测试库可能没有 app_meta
        return ""
    return str(row[0]) if row and row[0] is not None else ""


def _bump_share_scale_revision(conn) -> str:
    value = str(time.time_ns())
    try:
        conn.execute(
            "INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (
                SHARE_SCALE_REVISION_KEY,
                value,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
    except Exception:  # noqa: BLE001
        pass
    return value


def upsert_day(date: str, shares_by_code: dict[str, float], known_codes: set[str]) -> int:
    """写入某日份额快照(仅落在册标的); 返回写入条数。

    如果修订的是历史日期（早于库里已有的最新份额日），或补出了此前缺失的历史日，
    记录一条待修复变化；最新一天盘后补份额属于正常增量，不触发历史重算。
    """
    rows = [{"date": date, "code": c, "shares_yi": v} for c, v in shares_by_code.items() if c in known_codes]
    if not rows:
        return 0
    conn = get_conn()
    max_before_row = conn.execute("SELECT MAX(date) FROM etf_shares").fetchone()
    max_before = str(max_before_row[0])[:10] if max_before_row and max_before_row[0] else None
    existing = {
        str(row["code"]): row["shares_yi"]
        for row in conn.execute("SELECT code, shares_yi FROM etf_shares WHERE date=?", (date,))
    }
    changed_codes = [
        row["code"]
        for row in rows
        if row["code"] in existing
        and (
            existing[row["code"]] is None
            or abs(float(existing[row["code"]]) - float(row["shares_yi"])) > 1e-9
        )
    ]
    inserted_codes = [row["code"] for row in rows if row["code"] not in existing]
    with conn:
        conn.executemany(
            """
            INSERT INTO etf_shares (date, code, shares_yi) VALUES (:date, :code, :shares_yi)
            ON CONFLICT(date, code) DO UPDATE SET shares_yi=excluded.shares_yi
            """,
            rows,
        )
    historical = bool(max_before and date < max_before and (changed_codes or inserted_codes))
    if historical:
        from pentad.finance.marketdata.changes import record_change

        record_change(
            conn,
            source="share_data",
            repair_from=date,
            change_date=date,
            detail=f"份额历史修订: 修改 {len(changed_codes)} 只, 补录 {len(inserted_codes)} 只",
        )
        with conn:
            conn.commit()
    return len(rows)


def existing_dates() -> set[str]:
    return {r["date"] for r in get_conn().execute("SELECT DISTINCT date FROM etf_shares")}


def history(code: str, limit: int = 2000) -> list[dict]:
    """按日期升序返回最近 limit 条份额(默认 2000, 覆盖 8 年交易日)。"""
    rows = (
        get_conn()
        .execute(
            "SELECT date, shares_yi FROM etf_shares WHERE code=? ORDER BY date DESC LIMIT ?",
            (code, limit),
        )
        .fetchall()
    )
    return [dict(r) for r in reversed(rows)]


def history_until(code: str, end: str, limit: int = 60) -> list[dict]:
    """截止 end 的最近 limit 条份额(份额 T+1 发布, 调用方先按发布日退一天)。"""
    rows = (
        get_conn()
        .execute(
            "SELECT date, shares_yi FROM etf_shares WHERE code=? AND date<=? ORDER BY date DESC LIMIT ?",
            (code, end, limit),
        )
        .fetchall()
    )
    return [dict(r) for r in reversed(rows)]


def latest_per_code() -> dict[str, str]:
    return {
        r["code"]: r["last_date"]
        for r in get_conn().execute("SELECT code, MAX(date) AS last_date FROM etf_shares GROUP BY code")
        if r["last_date"]
    }


JUMP_SCAN_RATIO = 1.3  # 单日份额倍率超出 1/1.3~1.3 才送甄别(更小的变化是正常申赎)


def jump_candidates(min_ratio: float = JUMP_SCAN_RATIO) -> list[dict[str, Any]]:
    """单日份额倍率超出 [1/min_ratio, min_ratio] 的跳变(含比值), 按代码/日期升序。"""
    rows = get_conn().execute(
        """
        SELECT code, date, shares_yi / prev AS ratio FROM (
            SELECT code, date, shares_yi, LAG(shares_yi) OVER (PARTITION BY code ORDER BY date) AS prev
            FROM etf_shares
        )
        WHERE prev > 0 AND shares_yi > 0 AND (shares_yi / prev >= ? OR shares_yi / prev <= ?)
        ORDER BY code, date
        """,
        (min_ratio, 1 / min_ratio),
    )
    return [dict(r) for r in rows]


def scale_events(code: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
    """已甄别的份额跳变; 不传 code 返回全部(code 用于批量归一)。"""
    sql = "SELECT code, date, ratio, method FROM etf_share_scale WHERE date <= ?"
    params: list[Any] = [end or "9999-12-31"]
    if code:
        sql += " AND code = ?"
        params.append(code)
    return [dict(r) for r in get_conn().execute(sql + " ORDER BY code, date", params)]


def upsert_scales(events: list[dict[str, Any]]) -> int:
    """写入甄别结果(幂等覆盖): events 每项含 code/date/ratio/method。

    只有新增事件或结论/比例变化时才递增 share_scale_revision 并写入历史变化日志；
    同一结论重复写入不会制造无意义的待修复任务。
    """
    if not events:
        return 0
    conn = get_conn()
    changed: list[dict[str, Any]] = []
    for event in events:
        code = str(event["code"])
        day = str(event["date"])[:10]
        ratio = float(event["ratio"])
        method = str(event["method"])
        existing = conn.execute(
            "SELECT ratio, method FROM etf_share_scale WHERE code=? AND date=?",
            (code, day),
        ).fetchone()
        if existing is None:
            changed.append({"code": code, "date": day, "ratio": ratio, "method": method})
            continue
        same_ratio = abs(float(existing["ratio"]) - ratio) <= 1e-9
        same_method = str(existing["method"]) == method
        if not (same_ratio and same_method):
            changed.append({"code": code, "date": day, "ratio": ratio, "method": method})
    if not changed:
        return len(events)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    from pentad.finance.marketdata.changes import record_change

    with conn:
        conn.executemany(
            """
            INSERT INTO etf_share_scale (code, date, ratio, method, detected_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(code, date) DO UPDATE SET
                ratio=excluded.ratio, method=excluded.method, detected_at=excluded.detected_at
            """,
            [(e["code"], e["date"], e["ratio"], e["method"], stamp) for e in changed],
        )
        _bump_share_scale_revision(conn)
        for event in changed:
            record_change(
                conn,
                source="share_scale",
                repair_from=event["date"],
                code=event["code"],
                change_date=event["date"],
                detail=f"份额跳变甄别: {event['method']} ratio={event['ratio']:.6f}",
            )
    return len(events)
