"""今日数据快照仓储：按 (trade_date, snapshot_at, kind) 读取压缩 JSON。

数据访问层（仅"查"）；表名引用 `app.finance.data.today_schema` 的 T_* 字典。
allweather_preview / pure_attack_preview 是盘中策略物化快照，只供今日页总览读取。
"""

from __future__ import annotations

import json
import sqlite3
import zlib
from typing import Any

from pentad.core.config import SNAPSHOT_INTERVAL_SEC
from pentad.finance.data.today_schema import T_TODAY_SNAPSHOT

PREVIEW_KIND = "allweather_preview"
PURE_ATTACK_PREVIEW_KIND = "pure_attack_preview"
PURE_DEFENSE_PREVIEW_KIND = "pure_defense_preview"
ATTACK_CASH_PREVIEW_KIND = "attack_cash_preview"
RETENTION_DAYS = 30
# 盘中排名与快照同频（60 秒一轮），页面只读取该值做展示。
RANKING_INTERVAL_SEC = SNAPSHOT_INTERVAL_SEC


def _decode(blob: bytes) -> dict[str, Any]:
    return json.loads(zlib.decompress(blob).decode("utf-8"))


def day_series(
    conn: sqlite3.Connection,
    kind: str,
    trade_date: str,
) -> list[dict[str, Any]]:
    """某日全部快照（时间正序）；用于统计盘中判定跳变，只读。"""
    rows = conn.execute(
        f"SELECT snapshot_at, payload FROM {T_TODAY_SNAPSHOT} "
        "WHERE kind=? AND trade_date=? ORDER BY snapshot_at",
        (kind, trade_date),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            out.append({"snapshot_at": str(row[0]), "payload": _decode(row[1])})
        except Exception:  # noqa: BLE001 - 单份损坏不影响统计
            continue
    return out


def latest(
    conn: sqlite3.Connection,
    kind: str,
    trade_date: str | None = None,
) -> dict[str, Any] | None:
    """最新一份快照；给 trade_date 时取该日，否则取全局最新。"""
    if trade_date:
        row = conn.execute(
            f"SELECT trade_date, snapshot_at, payload, generated_at FROM {T_TODAY_SNAPSHOT} "
            "WHERE kind=? AND trade_date=? ORDER BY snapshot_at DESC LIMIT 1",
            (kind, trade_date),
        ).fetchone()
    else:
        row = conn.execute(
            f"SELECT trade_date, snapshot_at, payload, generated_at FROM {T_TODAY_SNAPSHOT} "
            "WHERE kind=? ORDER BY trade_date DESC, snapshot_at DESC LIMIT 1",
            (kind,),
        ).fetchone()
    if row is None:
        return None
    return {
        "trade_date": row["trade_date"],
        "snapshot_at": row["snapshot_at"],
        "payload": _decode(row["payload"]),
        "generated_at": row["generated_at"],
    }
