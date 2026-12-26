"""公司行为/前复权事件的读写、应用与版本号。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from pentad.core.revision import bump
from pentad.finance.marketdata import adjustments as pure

QFQ_REVISION_KEY = "qfq_revision"
REBUILD_SINCE_KEY = "adjust_rebuild_since"
LAST_FULL_REPAIR_KEY = "adjust_last_full_repair_at"

TRUSTED_BASIS = {"source_full_repair", "seed", "incremental_full_pull", "manual"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS etf_adjust_event (
    code TEXT NOT NULL,
    ex_date TEXT NOT NULL,
    kind TEXT NOT NULL,
    factor REAL NOT NULL DEFAULT 1.0,
    offset REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL,
    evidence_json TEXT,
    detected_at TEXT NOT NULL,
    applied_at TEXT,
    applied_factor REAL,
    applied_offset REAL,
    basis_version TEXT,
    note TEXT,
    PRIMARY KEY (code, ex_date)
);
CREATE INDEX IF NOT EXISTS idx_adjust_event_code_date ON etf_adjust_event (code, ex_date);
CREATE INDEX IF NOT EXISTS idx_adjust_event_date ON etf_adjust_event (ex_date);
CREATE INDEX IF NOT EXISTS idx_adjust_event_pending ON etf_adjust_event (applied_at);
CREATE TABLE IF NOT EXISTS etf_adjust_state (
    code TEXT PRIMARY KEY,
    basis_kind TEXT NOT NULL,
    basis_version TEXT NOT NULL,
    basis_at TEXT NOT NULL,
    last_audit_at TEXT,
    last_audit_end TEXT,
    pending_reason TEXT,
    note TEXT
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, _now()),
    )


def qfq_revision(conn: sqlite3.Connection) -> str | None:
    return _meta_get(conn, QFQ_REVISION_KEY)


def bump_qfq_revision(conn: sqlite3.Connection) -> str:
    return bump(conn, QFQ_REVISION_KEY)


def get_state(conn: sqlite3.Connection, code: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM etf_adjust_state WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


def is_trusted(conn: sqlite3.Connection, code: str) -> bool:
    state = get_state(conn, code)
    return bool(state and state.get("basis_kind") in TRUSTED_BASIS and not state.get("pending_reason"))


def upsert_state(
    conn: sqlite3.Connection,
    code: str,
    basis_kind: str,
    basis_version: str,
    *,
    pending_reason: str | None = None,
    note: str | None = None,
    last_audit_end: str | None = None,
) -> None:
    now = _now()
    conn.execute(
        "INSERT INTO etf_adjust_state "
        "(code, basis_kind, basis_version, basis_at, last_audit_at, last_audit_end, pending_reason, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(code) DO UPDATE SET "
        "basis_kind=excluded.basis_kind, basis_version=excluded.basis_version, "
        "basis_at=excluded.basis_at, last_audit_at=excluded.last_audit_at, "
        "last_audit_end=COALESCE(excluded.last_audit_end, etf_adjust_state.last_audit_end), "
        "pending_reason=excluded.pending_reason, note=COALESCE(excluded.note, etf_adjust_state.note)",
        (code, basis_kind, basis_version, now, now, last_audit_end, pending_reason, note),
    )


def touch_audit(conn: sqlite3.Connection, code: str, end: str) -> None:
    """记录一次重叠审计；没有基准状态的 code 标为 unknown（不可信）。"""
    now = _now()
    existing = get_state(conn, code)
    if existing:
        conn.execute(
            "UPDATE etf_adjust_state SET last_audit_at=?, last_audit_end=? WHERE code=?",
            (now, end, code),
        )
    else:
        conn.execute(
            "INSERT INTO etf_adjust_state "
            "(code, basis_kind, basis_version, basis_at, last_audit_at, last_audit_end) "
            "VALUES (?, 'unknown', '', ?, ?, ?)",
            (code, now, now, end),
        )


def upsert_event(
    conn: sqlite3.Connection,
    code: str,
    event: pure.InferredEvent | Mapping[str, Any],
    *,
    source: str,
    applied: bool = False,
    basis_version: str | None = None,
    evidence: Mapping[str, Any] | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    ex_date, factor, offset, kind, evidence = _describe(event, evidence)
    now = _now()
    conn.execute(
        "INSERT INTO etf_adjust_event "
        "(code, ex_date, kind, factor, offset, source, evidence_json, detected_at, "
        " applied_at, applied_factor, applied_offset, basis_version, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(code, ex_date) DO UPDATE SET "
        "kind=excluded.kind, factor=excluded.factor, offset=excluded.offset, "
        "source=excluded.source, evidence_json=excluded.evidence_json, "
        "applied_at=COALESCE(etf_adjust_event.applied_at, excluded.applied_at), "
        "applied_factor=COALESCE(etf_adjust_event.applied_factor, excluded.applied_factor), "
        "applied_offset=COALESCE(etf_adjust_event.applied_offset, excluded.applied_offset), "
        "basis_version=COALESCE(etf_adjust_event.basis_version, excluded.basis_version), "
        "note=COALESCE(excluded.note, etf_adjust_event.note)",
        (
            code,
            ex_date,
            kind,
            factor,
            offset,
            source,
            json.dumps(dict(evidence), ensure_ascii=False) if evidence else None,
            now,
            now if applied else None,
            factor if applied else None,
            offset if applied else None,
            basis_version if applied else None,
            note,
        ),
    )
    row = conn.execute("SELECT * FROM etf_adjust_event WHERE code=? AND ex_date=?", (code, ex_date)).fetchone()
    return dict(row) if row else {}


def mark_event_applied(
    conn: sqlite3.Connection,
    code: str,
    ex_date: str,
    factor: float,
    offset: float,
    basis_version: str | None,
) -> None:
    conn.execute(
        "UPDATE etf_adjust_event SET applied_at=?, applied_factor=?, applied_offset=?, "
        "basis_version=COALESCE(?, basis_version) WHERE code=? AND ex_date=?",
        (_now(), factor, offset, basis_version, code, ex_date),
    )


def apply_event(
    conn: sqlite3.Connection,
    code: str,
    event: Mapping[str, Any] | pure.InferredEvent,
    *,
    source: str = "overlap_audit",
    force: bool = False,
) -> int:
    """把一个事件的仿射变换应用到除权日前的 qfq OHLC; 幂等。"""
    ex_date, factor, offset, kind, evidence = _fields(event)
    if not force and not is_trusted(conn, code):
        raise ValueError(f"{code} qfq 基准未修复, 不能增量套用事件")
    existing = conn.execute(
        "SELECT applied_at FROM etf_adjust_event WHERE code=? AND ex_date=?", (code, ex_date)
    ).fetchone()
    if existing and existing["applied_at"]:
        return 0
    version = bump_qfq_revision(conn)
    updated = conn.execute(
        "UPDATE etf_daily SET "
        "open=CASE WHEN open IS NULL THEN NULL ELSE open * ? + ? END, "
        "high=CASE WHEN high IS NULL THEN NULL ELSE high * ? + ? END, "
        "low=CASE WHEN low IS NULL THEN NULL ELSE low * ? + ? END, "
        "close=CASE WHEN close IS NULL THEN NULL ELSE close * ? + ? END "
        "WHERE code=? AND date < ?",
        (factor, offset, factor, offset, factor, offset, factor, offset, code, ex_date),
    ).rowcount
    upsert_event(
        conn,
        code,
        {"ex_date": ex_date, "factor": factor, "offset": offset, "kind": kind},
        source=source,
        applied=True,
        basis_version=version,
        evidence=evidence,
    )
    mark_event_applied(conn, code, ex_date, factor, offset, version)
    set_rebuild_since(conn, ex_date)
    from pentad.finance.marketdata.changes import record_change

    record_change(
        conn,
        source="price_adjust",
        repair_from=ex_date,
        code=code,
        change_date=ex_date,
        detail=f"{kind} factor={factor:.10f} offset={offset:.10f} qfq_revision={version}",
    )
    return int(updated)


def set_rebuild_since(conn: sqlite3.Connection, since: str) -> None:
    current = _meta_get(conn, REBUILD_SINCE_KEY)
    value = min(current, since) if current else since
    _meta_set(conn, REBUILD_SINCE_KEY, value)


def pending_events(conn: sqlite3.Connection, code: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM etf_adjust_event WHERE applied_at IS NULL"
    params: list[Any] = []
    if code:
        sql += " AND code=?"
        params.append(code)
    sql += " ORDER BY ex_date, code"
    return [dict(row) for row in conn.execute(sql, params)]


def _fields(event: Mapping[str, Any] | pure.InferredEvent) -> tuple:
    if isinstance(event, pure.InferredEvent):
        ex_date, factor, offset, kind = event.ex_date, event.factor, event.offset, event.kind
        evidence: Mapping[str, Any] | None = {
            "pre_samples": event.pre_samples,
            "post_samples": event.post_samples,
            "residual": event.residual,
        }
    else:
        ex_date = str(event["ex_date"])
        factor = float(event.get("factor", 1.0))
        offset = float(event.get("offset", 0.0))
        kind = str(event.get("kind", "unknown"))
        evidence = event.get("evidence")  # type: ignore[assignment]
    return ex_date, factor, offset, kind, evidence


def _describe(event: Mapping[str, Any] | pure.InferredEvent, evidence: Mapping[str, Any] | None) -> tuple:
    if isinstance(event, pure.InferredEvent):
        ex_date = event.ex_date
        factor = round(event.factor, 10)
        offset = round(event.offset, 10)
        kind = event.kind
        evidence = evidence or {
            "pre_samples": event.pre_samples,
            "post_samples": event.post_samples,
            "residual": event.residual,
        }
    else:
        ex_date = str(event["ex_date"])
        factor = round(float(event.get("factor", 1.0)), 10)
        offset = round(float(event.get("offset", 0.0)), 10)
        kind = str(event.get("kind", "unknown"))
    return ex_date, factor, offset, kind, evidence
