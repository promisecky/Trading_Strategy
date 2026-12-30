"""从已落库事实派生“今日数据”：没有 today_snapshot 的新交易日兜底。

只读 `ranking_run` / `ranking_daily` / `ranking_detail_daily` / `fact_macro_*`，
不计算策略、不写任何表。页面因此始终显示最近一个已结算交易日，而不会把
盘中实时值混进正式事实。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from pentad.finance.rankings_api import get_ranking_reader


def latest_ranking_day(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT signal_date FROM ranking_run WHERE status IN ('ok', 'empty') "
        "ORDER BY signal_date DESC LIMIT 1"
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def latest_macro_day(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT MAX(signal_date) FROM fact_macro_daily").fetchone()
    return str(row[0])[:10] if row and row[0] else None


def empty_market(day: str) -> dict[str, Any]:
    """空库/未产生任何事实时的占位，绝不读取盘中实时值。"""
    return {
        "trade_date": day,
        "as_of": day,
        "quote_as_of": None,
        "live": False,
        "breadth60": None,
        "up_ratio_ma10": None,
        "above": 0,
        "below": 0,
        "valid": 0,
        "missing": 0,
        "up": 0,
        "down": 0,
        "flat": 0,
        "median_pct": None,
        "hs300": None,
        "hs300_vol20": None,
        "is_previous": day != datetime.now().strftime("%Y-%m-%d"),
        "is_trading": False,
        "is_trading_day": False,
        "threshold": 0.30,
        "points": [],
    }


def _previous_day(conn: sqlite3.Connection, day: str) -> str | None:
    row = conn.execute(
        "SELECT MAX(signal_date) FROM ranking_run WHERE status IN ('ok', 'empty') AND signal_date < ?",
        (day,),
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _etf_names(conn: sqlite3.Connection) -> dict[str, str]:
    return {str(row[0]): str(row[1]) for row in conn.execute("SELECT code, name FROM etfs")}


def _quotes(conn: sqlite3.Connection, day: str) -> dict[str, tuple[float | None, float | None]]:
    """code -> (close, pct)；展示价优先未复权，涨跌幅用前复权收盘计算以跨过除权日。"""
    prev = conn.execute("SELECT MAX(date) FROM etf_daily WHERE date < ?", (day,)).fetchone()
    prev_day = str(prev[0])[:10] if prev and prev[0] else None
    display: dict[str, dict[str, float]] = {day: {}, prev_day or "": {}}
    adjusted: dict[str, dict[str, float]] = {day: {}, prev_day or "": {}}
    if prev_day:
        for row in conn.execute(
            "SELECT date, code, COALESCE(raw_close, close) AS px, close AS adj "
            "FROM etf_daily WHERE date IN (?, ?)",
            (day, prev_day),
        ):
            date_text = str(row["date"])
            code = str(row["code"])
            if row["px"] is not None:
                display[date_text][code] = float(row["px"])
            if row["adj"] is not None:
                adjusted[date_text][code] = float(row["adj"])
    out: dict[str, tuple[float | None, float | None]] = {}
    for code, close in display[day].items():
        before = adjusted.get(prev_day or "", {}).get(code)
        adj_close = adjusted[day].get(code)
        pct = (adj_close / before - 1.0) if before and adj_close is not None else None
        out[code] = (close, pct)
    return out


def _rank_map(conn: sqlite3.Connection, strategy: str, day: str | None) -> dict[str, int]:
    if not day:
        return {}
    return {
        str(row["code"]): int(row["rank"])
        for row in conn.execute(
            "SELECT code, rank FROM ranking_daily WHERE strategy=? AND signal_date=? AND rank IS NOT NULL",
            (strategy, day),
        )
    }


def _attack_rows(
    conn: sqlite3.Connection,
    day: str,
    names: dict[str, str],
    quotes: dict[str, tuple[float | None, float | None]],
    prev_ranks: dict[str, int],
    detail: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for row in conn.execute(
        "SELECT code, score, rank FROM ranking_daily "
        "WHERE strategy='attack' AND signal_date=? AND in_pool=1 ORDER BY rank, code",
        (day,),
    ):
        code = str(row["code"])
        item = detail.get(code) or {}
        close, pct = quotes.get(code, (None, None))
        rows.append(
            {
                "code": code,
                "name": names.get(code),
                "theme": None,
                "stage": item.get("stage") or item.get("stage_text"),
                "reason_text": item.get("reason_text") or item.get("stage_text"),
                "last_bar": day,
                "last_close": close,
                "last_pct": pct,
                "attack_rank": row["rank"],
                "attack_score": row["score"],
                "score": row["score"],
                "prev_rank": prev_ranks.get(code),
                "core_factors": item.get("core_factors"),
                "selected": False,
            }
        )
    return rows


def _defense_rows(
    conn: sqlite3.Connection,
    day: str,
    names: dict[str, str],
    quotes: dict[str, tuple[float | None, float | None]],
    prev_ranks: dict[str, int],
    detail: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for row in conn.execute(
        "SELECT code, score, rank, status FROM ranking_daily "
        "WHERE strategy='defense' AND signal_date=? AND in_pool=1 ORDER BY rank, code",
        (day,),
    ):
        code = str(row["code"])
        item = dict(detail.get(code) or {})
        close, pct = quotes.get(code, (None, None))
        item.setdefault("code", code)
        item.setdefault("name", names.get(code))
        item.setdefault("rank", row["rank"])
        item.setdefault("score", row["score"])
        item.setdefault("last_pct", pct)
        item.setdefault("last_close", close)
        item.setdefault("prev_rank", prev_ranks.get(code))
        item.setdefault("selected", str(row["status"] or "") == "selected")
        item.setdefault("status", row["status"])
        rows.append(item)
    return rows


def rankings(conn: sqlite3.Connection, day: str) -> dict[str, Any]:
    """构造与 today_snapshot 相同形状的进攻/防御排名快照。"""
    names = _etf_names(conn)
    quotes = _quotes(conn, day)
    prev_day = _previous_day(conn, day)
    prev_attack = _rank_map(conn, "attack", prev_day)
    prev_defense = _rank_map(conn, "defense", prev_day)
    ranking_reader = get_ranking_reader()
    attack_detail = (ranking_reader.factors("attack", day) or {}).get("details", {})
    defense_detail = (ranking_reader.factors("defense", day) or {}).get("details", {})

    attack_rows = _attack_rows(conn, day, names, quotes, prev_attack, attack_detail)
    defense_rows = _defense_rows(conn, day, names, quotes, prev_defense, defense_detail)

    def snapshot(strategy: str, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        run = conn.execute(
            "SELECT rows_total, generated_at FROM ranking_run WHERE strategy=? AND signal_date=?",
            (strategy, day),
        ).fetchone()
        if run is None:
            return None
        payload = {
            "trade_date": day,
            "as_of": day,
            "live": False,
            "scored": int(run["rows_total"] or 0),
            "prev_rank_available": prev_day is not None,
            "rows": rows,
        }
        return {
            "trade_date": day,
            "snapshot_at": f"{day} 18:30:00",
            "payload": payload,
            "generated_at": run["generated_at"],
        }

    return {
        "attack": snapshot("attack", attack_rows),
        "defense": snapshot("defense", defense_rows),
    }


def _breadth_counts(conn: sqlite3.Connection, day: str) -> tuple[int, int, int]:
    row = conn.execute(
        "SELECT SUM(above) AS above, SUM(1 - above) AS below, COUNT(*) AS valid "
        "FROM fact_macro_breadth WHERE signal_date=?",
        (day,),
    ).fetchone()
    if row is None or not row["valid"]:
        return 0, 0, 0
    return int(row["above"] or 0), int(row["below"] or 0), int(row["valid"] or 0)


def _points(conn: sqlite3.Connection, day: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in conn.execute(
        "SELECT * FROM fact_macro_intraday WHERE trade_date=? ORDER BY ts", (day,)
    ):
        out.append(
            {
                "ts": str(row["ts"]),
                "time": str(row["ts"])[11:16],
                "breadth60": row["breadth60"],
                "up_ratio_ma10": row["up_ratio_ma10"] if "up_ratio_ma10" in row.keys() else None,
                "above": int(row["above"]),
                "below": int(row["below"]),
                "valid": int(row["valid"]),
                "up": int(row["up"] or 0),
                "down": int(row["down"] or 0),
                "flat": int(row["flat"] or 0),
                "median_pct": row["median_pct"],
                "hs300_price": row["hs300_price"],
                "hs300_pct": row["hs300_pct"],
                "hs300_vol20": row["hs300_vol20"] if "hs300_vol20" in row.keys() else None,
            }
        )
    return out


def _hs300_pct(conn: sqlite3.Connection, day: str) -> float | None:
    rows = conn.execute(
        "SELECT close FROM index_daily WHERE code='000300' AND date<=? ORDER BY date DESC LIMIT 2",
        (day,),
    ).fetchall()
    if len(rows) < 2 or not rows[1]["close"]:
        return None
    return float(rows[0]["close"]) / float(rows[1]["close"]) - 1.0


def market(conn: sqlite3.Connection, day: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM fact_macro_daily WHERE signal_date=?", (day,)).fetchone()
    above, below, valid = _breadth_counts(conn, day)
    today = datetime.now().strftime("%Y-%m-%d")
    if row is None:
        empty = empty_market(day)
        empty.update(above=above, below=below, valid=valid, points=_points(conn, day))
        return empty
    return {
        "trade_date": day,
        "as_of": day,
        "quote_as_of": str(row["generated_at"] or day),
        "live": False,
        "breadth60": row["breadth60"],
        "up_ratio_ma10": row["up_ratio_ma10"] if "up_ratio_ma10" in row.keys() else None,
        "above": above,
        "below": below,
        "valid": valid,
        "missing": 0,
        "up": int(row["ret1_up"] or 0),
        "down": int(row["ret1_down"] or 0),
        "flat": int(row["ret1_flat"] or 0),
        "median_pct": row["median_ret1"],
        "hs300": {
            "price": row["hs300_close"],
            "pct": _hs300_pct(conn, day),
            "ma250": row["hs300_ma250"] if "hs300_ma250" in row.keys() else None,
        },
        # 危险象限标志透传给今日页（决策流水线的“翻译”一步展示用）
        "risk_condition": (
            bool(row["risk_condition"]) if "risk_condition" in row.keys() else None
        ),
        "hs300_vol20": row["hs300_vol20"] if "hs300_vol20" in row.keys() else None,
        "is_previous": day != today,
        "is_trading": False,
        "is_trading_day": False,
        "threshold": row["breadth_threshold"] or 0.30,
        "points": _points(conn, day),
    }
