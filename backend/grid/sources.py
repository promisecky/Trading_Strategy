"""日K网格工作台数据源层: 沪深 A 股 / 场内 ETF 的不复权日K(腾讯, 多镜像分块)。

为什么要两套复权序列: 网格线必须落在**真实成交价**上(不复权), 但"今天的前收"
是交易所按除权调整后的价格 —— 不复权序列自身看不出基准是否跳过。用
不复权/前复权 的同日收益比反推当日前收:
    f = (raw_close_t / raw_close_{t-1}) ÷ (qfq_close_t / qfq_close_{t-1})
    prev_close_t = raw_close_{t-1} × f      (f≠1 即为已核实的除权/送转事件)
据此可以区分"真实跳空"(f=1, 保留波动)与"除权跳空"(f<1, 折价基准)。

fail-closed: 复权序列缺失时 prev_close 存 NULL(无法核实), 大跳空由引擎拦截,
绝不用"上一交易日收盘"顶替, 否则除权会被当成真实暴跌。
"""

from __future__ import annotations

from datetime import datetime

from base.config import ETFS
from base.store.calendar_repo import get_trade_days
from grid import config, store
from grid.market_data import (
    _DATE_FMT,
    _chunks,
    _etf_events,
    _fetch_chunk,
    _get_json,
    _stock_events,
    classify,
    fetch_daily,
    fetch_quote_meta,
    secid_of,
    symbol_of,
    tick_of,
)
from grid.symbols import _parse_suggest, _py, build_symbol_index, refresh_symbols_async, search_symbols


def _last_trade_day() -> str:
    days = get_trade_days(end=datetime.now().strftime(_DATE_FMT))
    return days[-1] if days else datetime.now().strftime(_DATE_FMT)


def ensure_loaded(code: str, force: bool = False) -> dict:
    """按需抓取并落库; 返回 meta(含 rows/first/last)。失败抛 RuntimeError(带可读原因)。"""
    ok, kind, reason = classify(code)
    if not ok:
        raise ValueError(reason)
    meta = store.get_meta(code)
    last_trade = _last_trade_day()
    same_ver = meta is not None and meta.get("schema_ver") == config.SCHEMA_VERSION
    fresh = same_ver and str(meta.get("last_date") or "") >= last_trade  # type: ignore[union-attr]
    if meta is not None and not force and fresh:
        return meta

    today = datetime.now().strftime(_DATE_FMT)
    start = config.DATA_START
    rows = fetch_daily(code, start, today)
    if not rows:
        if meta:
            return meta  # 抓取失败不清空存量(降级用旧数据)
        raise RuntimeError(f"{code} 未取到日K: 代码可能不存在或数据源暂不可用")

    store.replace_kline(
        code,
        [
            (r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"], r["prev_close"], r["adj_factor"])
            for r in rows
        ],
        config.SOURCE_RAW,
    )
    info = fetch_quote_meta(code)
    name = info.get("name") or (meta or {}).get("name") or (ETFS.get(code) or {}).get("name") or code
    notes = []
    unverified = sum(1 for r in rows if r["prev_close"] is None)
    if unverified > 1:
        notes.append(f"{unverified} 个交易日无法核实前收(复权序列缺失), 遇大跳空将拦截")
    events = [r["date"] for r in rows if abs((r["adj_factor"] or 1.0) - 1.0) >= config.ADJ_EVENT_TOL]
    if events:
        notes.append(f"检出 {len(events)} 次前收基准变化(除权/送转), 最近: {events[-1]}")
    new_meta: dict = {
        "code": code,
        "name": name,
        "kind": kind,
        "tick": tick_of(kind),
        "lot": config.LOT,
        "source": config.SOURCE_RAW,
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "rows": len(rows),
        "notes": "; ".join(notes),
        "schema_ver": config.SCHEMA_VERSION,
    }
    store.upsert_meta(new_meta)
    return store.get_meta(code) or new_meta


__all__ = [
    "_chunks",
    "_etf_events",
    "_fetch_chunk",
    "_get_json",
    "_parse_suggest",
    "_py",
    "_stock_events",
    "build_symbol_index",
    "classify",
    "ensure_loaded",
    "fetch_daily",
    "fetch_quote_meta",
    "refresh_symbols_async",
    "search_symbols",
    "secid_of",
    "symbol_of",
    "tick_of",
]
