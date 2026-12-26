"""换仓事件读模型：官方账本的实际换仓记录与当日新进/清仓标的。

只读 `allweather_state_daily` / `allweather_trade_ledger`，不写任何表、不触发计算。
供今日页月历翻月按需加载（默认视图用 /api/today 预取的最近 5 次）。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.finance.allweather.reasons import reason_text


def rebalance_events(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """返回 [start, end] 内的实际换仓事件（倒序）：日期、当时牛熊、状态转移、原因与进出标的。

    - `added`：当日账本里 prev_weight≈0 的买入（新进入组合的标的）；
    - `removed`：当日账本里 target_weight≈0 的卖出（清仓离场的标的）；
    - 各截断 6 条，完整成交见 `/api/allweather/days/{date}`；
    - 无记录返回空列表，不抛错。
    """
    clauses: list[str] = ["is_rebalance = 1"]
    params: list[Any] = []
    if start:
        clauses.append("date >= ?")
        params.append(start)
    if end:
        clauses.append("date <= ?")
        params.append(end)
    limit_sql = f" LIMIT {int(limit)}" if limit else ""
    rows = conn.execute(
        "SELECT date, reason, regime, state_before, state FROM allweather_state_daily "
        f"WHERE {' AND '.join(clauses)} ORDER BY date DESC{limit_sql}",
        params,
    ).fetchall()
    if not rows:
        return []
    days = [str(row["date"])[:10] for row in rows]
    trades_by_day: dict[str, list[Any]] = {day: [] for day in days}
    placeholders = ",".join("?" for _ in days)
    for trade in conn.execute(
        "SELECT date, code, name, action, prev_weight, target_weight "
        f"FROM allweather_trade_ledger WHERE date IN ({placeholders})",
        tuple(days),
    ):
        trades_by_day.setdefault(str(trade["date"])[:10], []).append(trade)
    events: list[dict[str, Any]] = []
    for row in rows:
        day = str(row["date"])[:10]
        added: list[dict[str, Any]] = []
        removed: list[dict[str, Any]] = []
        for trade in trades_by_day.get(day, []):
            if str(trade["action"]) == "buy" and float(trade["prev_weight"] or 0) <= 1e-6:
                added.append({"code": str(trade["code"]), "name": trade["name"]})
            elif str(trade["action"]) == "sell" and float(trade["target_weight"] or 0) <= 1e-6:
                removed.append({"code": str(trade["code"]), "name": trade["name"]})
        events.append(
            {
                "date": day,
                "reason": str(row["reason"]),
                "reason_text": reason_text(str(row["reason"])),
                "regime": row["regime"],
                "state_before": row["state_before"],
                "state": row["state"],
                "added": added[:6],
                "removed": removed[:6],
            }
        )
    return events
