"""今日实时广度：用物化快照的 ma59 阈值 + 全市场实时现价，随统一盘中快照每 60 秒采样。

口径：现价 > 前 59 个收盘均值，等价于“若今日按现价收盘，收盘价高于 MA60”。
这只是盘中估算，不覆盖官方收盘 breadth60；points 落库用于画今日走势。
"""
from __future__ import annotations

import statistics
import threading
import time
from datetime import datetime
from typing import Any

from pentad.core import clock as data_clock
from pentad.core.config import SNAPSHOT_INTERVAL_SEC
from pentad.core.contracts import BREADTH_THRESHOLD
from pentad.finance.allweather.engine.factors.volatility import compute_vol20_series
from pentad.finance.macro.data import store as analytics_repo
from pentad.finance.macro.indicator import (
    point_up_ratio,
    projected_up_ratio_ma10,
)
from pentad.finance.marketdata_api import get_market_reader

SAMPLE_INTERVAL_SEC = SNAPSHOT_INTERVAL_SEC
_CACHE_SEC = SNAPSHOT_INTERVAL_SEC
_INDEX_CODE = "000300"
SESSION_START = (9, 15)  # 9:15 前仍展示上一交易日盘中走势
SESSION_END = (15, 5)  # 收盘后 5 分钟，留出最后一笔现价
LUNCH_START = (11, 30)
LUNCH_END = (13, 0)

_compute_lock = threading.Lock()
_last: dict[str, Any] | None = None


def _today(now: datetime) -> str:
    return now.strftime("%Y-%m-%d")


def _is_trading_day(conn: Any, day: str) -> bool:
    return conn.execute("SELECT 1 FROM trade_calendar WHERE date = ? LIMIT 1", (day,)).fetchone() is not None


def _in_sample_window(now: datetime) -> bool:
    """连续竞价 + 收盘后 5 分钟，留出 15:00 最后一笔现价。"""
    if get_market_reader().is_trading_time(now):
        return True
    return now.hour == SESSION_END[0] and now.minute <= SESSION_END[1]


def _latest_signal_date(conn: Any) -> str | None:
    row = conn.execute("SELECT MAX(signal_date) FROM fact_macro_breadth").fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _thresholds(conn: Any, signal_date: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT code, name, ma59 FROM fact_macro_breadth WHERE signal_date = ? AND ma59 IS NOT NULL",
        (signal_date,),
    )
    return [dict(r) for r in rows]


def _intraday_hs300_vol20(conn: Any, today: str, live_price: float | None) -> float | None:
    """盘中估算：用截至 T-1 的沪深300收盘 + 当前实时价，计算当日 20 日年化波动率。"""
    if live_price is None or not live_price > 0:
        return None
    rows = conn.execute(
        "SELECT date, close FROM index_daily WHERE code='000300' AND date < ? "
        "AND close IS NOT NULL AND close > 0 ORDER BY date DESC LIMIT 25",
        (today,),
    ).fetchall()
    closes = {str(row[0])[:10]: float(row[1]) for row in reversed(rows)}
    closes[today] = float(live_price)
    dates, vols = compute_vol20_series(closes)
    if dates and dates[-1] == today:
        return round(float(vols[-1]), 8)
    return None


def _empty_state(today: str, as_of: str | None) -> dict[str, Any]:
    return {
        "trade_date": today,
        "as_of": as_of,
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
    }


def _state_from_point(today: str, as_of: str | None, point: dict[str, Any]) -> dict[str, Any]:
    return {
        "trade_date": today,
        "as_of": as_of,
        "quote_as_of": point.get("ts"),
        "live": False,
        "breadth60": point.get("breadth60"),
        "up_ratio_ma10": point.get("up_ratio_ma10"),
        "above": int(point.get("above") or 0),
        "below": int(point.get("below") or 0),
        "valid": int(point.get("valid") or 0),
        "missing": 0,
        "up": int(point.get("up") or 0),
        "down": int(point.get("down") or 0),
        "flat": int(point.get("flat") or 0),
        "median_pct": point.get("median_pct"),
        "hs300": (
            {"price": point.get("hs300_price"), "pct": point.get("hs300_pct")}
            if point.get("hs300_price") is not None
            else None
        ),
        "hs300_vol20": point.get("hs300_vol20"),
    }


def _series(conn: Any, today: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in analytics_repo.list_macro_intraday(conn, today):
        ts = str(row["ts"])
        out.append(
            {
                "ts": ts,
                "time": ts[11:16] if len(ts) >= 16 else ts,
                "breadth60": row["breadth60"],
                "up_ratio_ma10": row.get("up_ratio_ma10"),
                "above": row["above"],
                "below": row["below"],
                "valid": row["valid"],
                "up": row["up"],
                "down": row["down"],
                "flat": row["flat"],
                "median_pct": row["median_pct"],
                "hs300_price": row["hs300_price"],
                "hs300_pct": row["hs300_pct"],
                "hs300_vol20": row.get("hs300_vol20"),
            }
        )
    return out


def _latest_intraday_day_before(conn: Any, today: str) -> str | None:
    row = conn.execute(
        "SELECT MAX(trade_date) FROM fact_macro_intraday WHERE trade_date < ?",
        (today,),
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _signal_date_on_or_before(conn: Any, day: str) -> str | None:
    row = conn.execute(
        "SELECT MAX(signal_date) FROM fact_macro_breadth WHERE signal_date <= ?",
        (day,),
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _session_started(conn: Any, today: str, now: datetime) -> bool:
    return _is_trading_day(conn, today) and (now.hour, now.minute) >= SESSION_START


def compute(
    conn: Any,
    now: datetime | None = None,
    force: bool = False,
    quotes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """抓一次全市场现价并落一个采样点；同一采样周期内复用缓存。

    quotes 可由编排层批量抓取后传入，避免宏观/排名各拉一次行情。
    """
    global _last
    now = now or datetime.now()
    today = _today(now)
    with _compute_lock:
        if (
            not force
            and _last is not None
            and _last.get("trade_date") == today
            and time.time() - float(_last.get("_cached_at") or 0) < _CACHE_SEC
        ):
            return {k: v for k, v in _last.items() if not k.startswith("_")}

        as_of = _latest_signal_date(conn)
        if not as_of:
            return _empty_state(today, None)
        rows = _thresholds(conn, as_of)
        if not rows:
            return _empty_state(today, as_of)

        codes = [str(row["code"]) for row in rows] + [_INDEX_CODE]
        if quotes is None:
            quotes = get_market_reader().quotes(codes, timeout=8.0)
        valid_quotes = {
            code: quote
            for code, quote in quotes.items()
            if quote.get("price") and quote.get("time") and str(quote["time"]).startswith(today)
        }
        if not valid_quotes:
            return _empty_state(today, as_of)

        above = below = valid = 0
        up = down = flat = 0
        pcts: list[float] = []
        for row in rows:
            quote = valid_quotes.get(str(row["code"]))
            if quote is None:
                continue
            price = float(quote["price"])
            ma59 = float(row["ma59"])
            if price > ma59:
                above += 1
            else:
                below += 1
            valid += 1
            pct = quote.get("pct")
            if pct is None:
                continue
            value = float(pct)
            pcts.append(value)
            if value > 0:
                up += 1
            elif value < 0:
                down += 1
            else:
                flat += 1

        if not valid:
            return _empty_state(today, as_of)
        quote_as_of = max(str(quote["time"]) for quote in valid_quotes.values())
        hs = valid_quotes.get(_INDEX_CODE)
        breadth = round(above / valid, 6)
        current_ratio = point_up_ratio(up, down, flat)
        up_ratio_ma10 = projected_up_ratio_ma10(conn, today, current_ratio)
        hs_price = float(hs["price"]) if hs is not None and hs.get("price") else None
        hs300_vol20 = _intraday_hs300_vol20(conn, today, hs_price)
        state = {
            "trade_date": today,
            "as_of": as_of,
            "quote_as_of": quote_as_of,
            "live": True,
            "breadth60": breadth,
            "up_ratio_ma10": up_ratio_ma10,
            "above": above,
            "below": below,
            "valid": valid,
            "missing": len(rows) - valid,
            "up": up,
            "down": down,
            "flat": flat,
            "median_pct": round(statistics.median(pcts), 6) if pcts else None,
            "hs300": (
                {"price": hs_price, "pct": hs.get("pct")}
                if hs is not None and hs_price is not None
                else None
            ),
            "hs300_vol20": hs300_vol20,
        }
        analytics_repo.insert_macro_intraday(
            conn,
            {
                "trade_date": today,
                "ts": quote_as_of,
                "above": above,
                "below": below,
                "valid": valid,
                "breadth60": breadth,
                "up": up,
                "down": down,
                "flat": flat,
                "median_pct": state["median_pct"],
                "hs300_price": hs_price,
                "hs300_pct": hs.get("pct") if hs is not None else None,
                "up_ratio_ma10": up_ratio_ma10,
                "hs300_vol20": hs300_vol20,
            },
        )
        _last = {**state, "_cached_at": time.time(), "_sampled_at_ms": data_clock.now_ms(now)}
        return state


def _next_sample_ms(
    now: datetime,
    last_sample_ms: int | None,
    sampling_active: bool,
    trading_day: bool,
) -> int | None:
    """下一次采样/恢复采样的服务端毫秒时间；收盘后和非交易日为 None。"""
    if not trading_day:
        return None
    today = _today(now)
    if sampling_active:
        return (last_sample_ms or data_clock.now_ms(now)) + SAMPLE_INTERVAL_SEC * 1000
    hm = (now.hour, now.minute)
    if hm < SESSION_START:
        return data_clock.at_ms(today, 9, 15)
    if LUNCH_START <= hm < LUNCH_END:
        return data_clock.at_ms(today, *LUNCH_END)
    return None


def snapshot(
    conn: Any,
    now: datetime | None = None,
    force: bool = False,
    quotes: dict[str, Any] | None = None,
    read_only: bool = False,
) -> dict[str, Any]:
    """盘中宏观快照；read_only=True 只读已落库点，不触发抓取。"""
    now = now or datetime.now()
    today = _today(now)
    as_of = _latest_signal_date(conn)
    trading_day = _is_trading_day(conn, today)
    in_window = trading_day and _in_sample_window(now)
    current = (
        compute(conn, now=now, force=force, quotes=quotes)
        if in_window and not read_only
        else None
    )
    points = _series(conn, today)
    trade_date = today
    is_previous = False
    if not points and not _session_started(conn, today, now):
        previous = _latest_intraday_day_before(conn, today)
        if previous:
            previous_points = _series(conn, previous)
            if previous_points:
                points = previous_points
                trade_date = previous
                is_previous = True
                current = _state_from_point(
                    previous,
                    _signal_date_on_or_before(conn, previous) or as_of,
                    previous_points[-1],
                )
    if current is None or (not current.get("live") and points and current.get("breadth60") is None):
        current = (
            _state_from_point(trade_date, as_of, points[-1]) if points else _empty_state(trade_date, as_of)
        )
    sampling_active = trading_day and in_window
    last_sample_ms = None
    if _last is not None and _last.get("trade_date") == trade_date:
        last_sample_ms = _last.get("_sampled_at_ms")
    return {
        **current,
        "trade_date": trade_date,
        "is_trading": get_market_reader().is_trading_time(now),
        "is_trading_day": trading_day,
        "is_previous": is_previous,
        "threshold": BREADTH_THRESHOLD,
        "server_now_ms": data_clock.now_ms(now),
        "sample_interval_sec": SAMPLE_INTERVAL_SEC,
        "last_sample_at_ms": last_sample_ms,
        "next_sample_at_ms": _next_sample_ms(now, last_sample_ms, sampling_active, trading_day),
        "sampling_active": sampling_active,
        "points": points,
    }


