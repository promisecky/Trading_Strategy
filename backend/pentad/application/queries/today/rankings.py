"""今日排名 section：进攻/防御盘中快照优先，缺失时回退正式排名并按持仓标注。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.application.queries.today.common import _now, _today
from pentad.core.db import get_conn


def _held_weights(readers: Readers, today: str) -> dict[str, float]:
    """最近正式记录的持仓权重：与今日总览的 official section 同源。"""
    official = readers.allweather.latest_official(today)
    positions = (official or {}).get("positions") or []
    return {
        str(item["code"]): float(item.get("weight") or 0.0)
        for item in positions
        if item.get("code") is not None
    }


def _annotate_snapshot(
    readers: Readers,
    snapshot: dict[str, Any] | None,
    strategy: str,
    held_weights: dict[str, float],
) -> dict[str, Any] | None:
    """读时给排名行补持仓/入选标记；不改写已落库快照。"""
    if snapshot is None:
        return None
    payload = snapshot.get("payload")
    if not isinstance(payload, dict):
        return snapshot
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return snapshot
    annotated_payload = {
        **payload,
        "rows": readers.rankings.annotate_rows(strategy, rows, held_weights),
    }
    return {**snapshot, "payload": annotated_payload}


def rankings(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """今日排名 section；依赖来自注入的 `Readers`（只读）。"""
    moment = _now(now)
    today = _today(moment)
    conn = get_conn()
    reader = readers.today
    settled_day = reader.latest_ranking_day(conn)
    settled_data = reader.settled_rankings(conn, settled_day) if settled_day else {"attack": None, "defense": None}
    if settled_day == today:
        # 当日正式排名落库后，不再回退到同一天的盘中快照。
        attack_today = None
        defense_today = None
        attack = settled_data.get("attack")
        defense = settled_data.get("defense")
        source = "settled" if (attack or defense) else "missing"
    else:
        attack_today = reader.latest_snapshot(conn, "ranking_attack", today)
        defense_today = reader.latest_snapshot(conn, "ranking_defense", today)
        attack = attack_today or settled_data.get("attack")
        defense = defense_today or settled_data.get("defense")
        intraday_count = int(attack_today is not None) + int(defense_today is not None)
        if intraday_count == 2:
            source = "intraday"
        elif intraday_count == 1:
            source = "mixed"
        elif settled_day:
            source = "settled"
        else:
            source = "missing"
    timestamps = [
        item["snapshot_at"]
        for item in (attack_today, defense_today)
        if item is not None
    ] or [
        item["snapshot_at"]
        for item in (attack, defense)
        if item is not None
    ]
    held_weights = _held_weights(readers, today)
    attack = _annotate_snapshot(readers, attack, "attack", held_weights)
    defense = _annotate_snapshot(readers, defense, "defense", held_weights)
    return {
        "source": source,
        "as_of": max(timestamps) if timestamps else None,
        "official_date": settled_day,
        "attack": attack,
        "defense": defense,
    }
