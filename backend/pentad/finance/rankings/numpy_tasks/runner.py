"""每日排名 NumPy 任务编排：分批计算 -> 批量写 ranking_* 三张表。

对外唯一入口：
- `run_rankings_numpy(conn, start, end, strategies=("attack", "defense"))`
  独立任务，返回处理交易日数与写入行数；只写 ranking_run / ranking_daily /
  ranking_detail_daily，不读写其他表、不联网。
"""

from __future__ import annotations

import json
import sqlite3
import time
import zlib
from datetime import datetime
from typing import Any

from pentad.finance.rankings.numpy_tasks.attack import compute_attack_days
from pentad.finance.rankings.numpy_tasks.defense import compute_defense_days
from pentad.finance.rankings.numpy_tasks.inputs import (
    load_attack_inputs,
    load_defense_inputs,
)
from pentad.finance.rankings.numpy_tasks.models import RankingDayOutput

_CHUNK_DAYS = 512


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _compress_detail(strategy: str, day: str, detail: dict[str, Any]) -> bytes:
    body = {"strategy": strategy, "date": day, **detail}
    return zlib.compress(
        json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )


def _write_chunk(
    conn: sqlite3.Connection,
    days: list[str],
    strategies: tuple[str, ...],
    outputs: list[RankingDayOutput],
) -> int:
    stamp = _stamp()
    rows_to_insert: list[dict[str, Any]] = []
    runs: list[dict[str, Any]] = []
    details: list[tuple[str, str, str, str | None, bytes]] = []
    for output in outputs:
        output.run["generated_at"] = stamp
        for row in output.rows:
            row["generated_at"] = stamp
        rows_to_insert.extend(output.rows)
        runs.append(output.run)
        details.append(
            (
                output.strategy,
                output.signal_date,
                stamp,
                output.run["qfq_revision"],
                _compress_detail(output.strategy, output.signal_date, output.detail),
            )
        )
    placeholders = ",".join("?" for _ in strategies)
    with conn:
        conn.execute(
            f"DELETE FROM ranking_daily WHERE signal_date BETWEEN ? AND ? AND strategy IN ({placeholders})",
            (days[0], days[-1], *strategies),
        )
        if rows_to_insert:
            conn.executemany(
                "INSERT INTO ranking_daily "
                "(strategy, signal_date, code, score, rank, in_pool, status, shares_through, "
                " qfq_revision, rule_version, generated_at) "
                "VALUES (:strategy, :signal_date, :code, :score, :rank, :in_pool, :status, "
                " :shares_through, :qfq_revision, :rule_version, :generated_at)",
                rows_to_insert,
            )
        if runs:
            conn.executemany(
                "INSERT INTO ranking_run "
                "(strategy, signal_date, status, rows_total, universe, shares_through, qfq_revision, "
                " rule_version, data_through, duration_ms, error, generated_at) "
                "VALUES (:strategy, :signal_date, :status, :rows_total, :universe, :shares_through, "
                " :qfq_revision, :rule_version, :data_through, :duration_ms, :error, :generated_at) "
                "ON CONFLICT(strategy, signal_date) DO UPDATE SET "
                "status=excluded.status, rows_total=excluded.rows_total, universe=excluded.universe, "
                "shares_through=excluded.shares_through, qfq_revision=excluded.qfq_revision, "
                "rule_version=excluded.rule_version, data_through=excluded.data_through, "
                "duration_ms=excluded.duration_ms, error=excluded.error, generated_at=excluded.generated_at",
                runs,
            )
        if details:
            conn.executemany(
                "INSERT INTO ranking_detail_daily "
                "(strategy, signal_date, generated_at, qfq_revision, payload) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(strategy, signal_date) DO UPDATE SET "
                "generated_at=excluded.generated_at, qfq_revision=excluded.qfq_revision, "
                "payload=excluded.payload",
                details,
            )
    return len(rows_to_insert)


def run_rankings_numpy(
    conn: sqlite3.Connection,
    start: str,
    end: str,
    strategies: tuple[str, ...] = ("attack", "defense"),
) -> dict[str, Any]:
    """每日排名 NumPy 任务：按区间批量重建 ranking_run / ranking_daily / ranking_detail_daily。"""
    started = time.monotonic()
    start = str(start)[:10]
    end = str(end)[:10]
    attack_needed = "attack" in strategies
    defense_needed = "defense" in strategies
    attack_inputs = load_attack_inputs(conn, start, end) if attack_needed else None
    defense_inputs = load_defense_inputs(conn, start, end) if defense_needed else None
    signal_days = list(
        attack_inputs.signal_days if attack_inputs is not None else defense_inputs.signal_days
    )
    if not signal_days:
        return {
            "start": start,
            "end": end,
            "days": 0,
            "attack": 0,
            "defense": 0,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    attack_total = 0
    defense_total = 0
    for chunk_start in range(0, len(signal_days), _CHUNK_DAYS):
        days = signal_days[chunk_start : chunk_start + _CHUNK_DAYS]
        outputs: list[RankingDayOutput] = []
        if attack_inputs is not None:
            attack_outputs = compute_attack_days(attack_inputs, days)
            outputs.extend(attack_outputs)
            attack_total += sum(len(item.rows) for item in attack_outputs)
        if defense_inputs is not None:
            defense_outputs = compute_defense_days(defense_inputs, days)
            outputs.extend(defense_outputs)
            defense_total += sum(len(item.rows) for item in defense_outputs)
        _write_chunk(conn, days, strategies, outputs)
    return {
        "start": signal_days[0],
        "end": signal_days[-1],
        "days": len(signal_days),
        "attack": attack_total,
        "defense": defense_total,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }


__all__ = ["run_rankings_numpy"]
