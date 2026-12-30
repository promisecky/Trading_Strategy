"""ETF 数据变化日志与派生版本标记。

职责边界：
- 记录任何可能改变历史口径的数据变化（复权事件、份额折算/修订、原始行情修正、分类变更）；
- 提供待修复变化查询、最早修复起点与修复完成标记；
- 维护 app_meta 中当前版本与最近一次派生同步版本，供自检和补丁流程比较。

本模块不重算宏观/排名/全天候；这些由应用层 `RepairDerivedData` 编排。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pentad.core.revision import bump

QFQ_REVISION_KEY = "qfq_revision"
SHARE_SCALE_REVISION_KEY = "share_scale_revision"
CATEGORY_REVISION_KEY = "etf_category_revision"
DERIVED_QFQ_KEY = "derived_qfq_revision"
DERIVED_SHARE_SCALE_KEY = "derived_share_scale_revision"
DERIVED_CATEGORY_KEY = "derived_category_revision"
DERIVED_SYNCED_THROUGH_KEY = "derived_synced_through"

REPAIR_MIN_DATE = "2015-01-05"  # 派生数据最早锚点；更早的行情修订不影响当前派生区间

REPAIR_SOURCES = (
    "price_adjust",
    "price_full_repair",
    "raw_data",
    "share_scale",
    "share_data",
    "category",
)


@dataclass(frozen=True)
class DataChange:
    """一条待处理/已处理的历史数据变化记录。"""

    id: int
    source: str
    code: str | None
    change_date: str | None
    repair_from: str
    detail: str | None
    detected_at: str
    status: str
    repaired_at: str | None
    repaired_until: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "code": self.code,
            "change_date": self.change_date,
            "repair_from": self.repair_from,
            "detail": self.detail,
            "detected_at": self.detected_at,
            "status": self.status,
            "repaired_at": self.repaired_at,
            "repaired_until": self.repaired_until,
        }


@dataclass(frozen=True)
class DataRevisions:
    """当前数据版本与最近一次派生同步版本的快照。"""

    qfq_revision: str
    share_scale_revision: str
    category_revision: str
    derived_qfq_revision: str | None
    derived_share_scale_revision: str | None
    derived_category_revision: str | None
    synced_through: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "qfq_revision": self.qfq_revision,
            "share_scale_revision": self.share_scale_revision,
            "category_revision": self.category_revision,
            "derived_qfq_revision": self.derived_qfq_revision,
            "derived_share_scale_revision": self.derived_share_scale_revision,
            "derived_category_revision": self.derived_category_revision,
            "synced_through": self.synced_through,
        }


from pentad.core.schema import T_APP_META  # noqa: E402
from pentad.finance.data.quality_schema import T_ETF_DATA_CHANGE  # noqa: E402


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    try:
        row = conn.execute(f"SELECT value FROM {T_APP_META} WHERE key=?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row and row[0] is not None else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    try:
        conn.execute(
            f"INSERT INTO {T_APP_META} (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, _now()),
        )
    except sqlite3.Error:
        # 最小测试库可能没有 app_meta；不阻断主数据写入。
        pass


# ============================ 增（审计写入） ============================

def record_change(
    conn: sqlite3.Connection,
    *,
    source: str,
    repair_from: str,
    code: str | None = None,
    change_date: str | None = None,
    detail: str | None = None,
) -> int | None:
    """记录一条历史变化；返回日志 id，表尚未建立时静默返回 None。"""
    if source not in REPAIR_SOURCES:
        raise ValueError(f"未知变化来源: {source}")
    if not repair_from:
        raise ValueError("repair_from 不能为空")
    normalized_from = max(str(repair_from)[:10], REPAIR_MIN_DATE)
    try:
        cur = conn.execute(
            f"INSERT INTO {T_ETF_DATA_CHANGE} "
            "(source, code, change_date, repair_from, detail, detected_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
            (
                source,
                code,
                change_date or repair_from,
                normalized_from,
                detail,
                _now(),
            ),
        )
    except sqlite3.Error:
        return None
    return int(cur.lastrowid) if cur.lastrowid is not None else None


def bump_category_revision(
    conn: sqlite3.Connection,
    *,
    detail: str,
    code: str | None = None,
    repair_from: str = "2015-01-01",
) -> None:
    """分类/行业/暴露/板块联动等口径变化：递增分类版本并写一条待修复日志。"""
    bump(conn, CATEGORY_REVISION_KEY)
    record_change(
        conn,
        source="category",
        code=code,
        repair_from=repair_from,
        change_date=_now()[:10],
        detail=detail,
    )


def _row_to_change(row: sqlite3.Row | tuple[Any, ...]) -> DataChange:
    # 允许 sqlite3.Row 或普通 tuple；按列顺序构造，避免依赖 row_factory。
    values = tuple(row)
    return DataChange(
        id=int(values[0]),
        source=str(values[1]),
        code=None if values[2] is None else str(values[2]),
        change_date=None if values[3] is None else str(values[3])[:10],
        repair_from=str(values[4])[:10],
        detail=None if values[5] is None else str(values[5]),
        detected_at=str(values[6]),
        status=str(values[7]),
        repaired_at=None if values[8] is None else str(values[8]),
        repaired_until=None if values[9] is None else str(values[9])[:10],
    )


# ============================ 查（只读） ============================

def pending_changes(conn: sqlite3.Connection) -> list[DataChange]:
    """按最早修复起点排序返回所有待修复历史变化。"""
    try:
        rows = conn.execute(
            f"SELECT id, source, code, change_date, repair_from, detail, detected_at, "
            f"status, repaired_at, repaired_until FROM {T_ETF_DATA_CHANGE} "
            "WHERE status='pending' ORDER BY repair_from, id"
        ).fetchall()
    except sqlite3.Error:
        return []
    return [_row_to_change(row) for row in rows]


def earliest_pending_repair_from(conn: sqlite3.Connection) -> str | None:
    changes = pending_changes(conn)
    return min((item.repair_from for item in changes), default=None)


# ============================ 改（修复消费标记） ============================

def mark_repaired(conn: sqlite3.Connection, ids: list[int], repaired_until: str) -> int:
    """把已重算完成的待处理变化标记为 repaired。"""
    if not ids:
        return 0
    placeholders = ",".join("?" for _ in ids)
    with conn:
        cur = conn.execute(
            f"UPDATE {T_ETF_DATA_CHANGE} SET status='repaired', repaired_at=?, repaired_until=? "
            f"WHERE status='pending' AND id IN ({placeholders})",
            [_now(), str(repaired_until)[:10], *[int(item) for item in ids]],
        )
    return int(cur.rowcount or 0)


def current_revisions(conn: sqlite3.Connection) -> DataRevisions:
    """读取当前 qfq/份额折算/分类版本及最近一次派生同步标记。"""
    return DataRevisions(
        qfq_revision=_meta_get(conn, QFQ_REVISION_KEY) or "",
        share_scale_revision=_meta_get(conn, SHARE_SCALE_REVISION_KEY) or "",
        category_revision=_meta_get(conn, CATEGORY_REVISION_KEY) or "",
        derived_qfq_revision=_meta_get(conn, DERIVED_QFQ_KEY),
        derived_share_scale_revision=_meta_get(conn, DERIVED_SHARE_SCALE_KEY),
        derived_category_revision=_meta_get(conn, DERIVED_CATEGORY_KEY),
        synced_through=_meta_get(conn, DERIVED_SYNCED_THROUGH_KEY),
    )


def mark_derived_synced(conn: sqlite3.Connection, repaired_until: str) -> DataRevisions:
    """记录派生数据已同步到当前原始数据版本。"""
    revisions = current_revisions(conn)
    with conn:
        _meta_set(conn, DERIVED_QFQ_KEY, revisions.qfq_revision)
        _meta_set(conn, DERIVED_SHARE_SCALE_KEY, revisions.share_scale_revision)
        _meta_set(conn, DERIVED_CATEGORY_KEY, revisions.category_revision)
        _meta_set(conn, DERIVED_SYNCED_THROUGH_KEY, str(repaired_until)[:10])
    return current_revisions(conn)


def revision_mismatches(revisions: DataRevisions) -> list[str]:
    """返回当前版本与派生同步版本之间的不一致项名称。"""
    out: list[str] = []
    if revisions.derived_qfq_revision is not None and revisions.derived_qfq_revision != revisions.qfq_revision:
        out.append("qfq_revision")
    if (
        revisions.derived_share_scale_revision is not None
        and revisions.derived_share_scale_revision != revisions.share_scale_revision
    ):
        out.append("share_scale_revision")
    if (
        revisions.derived_category_revision is not None
        and revisions.derived_category_revision != revisions.category_revision
    ):
        out.append("category_revision")
    return out
