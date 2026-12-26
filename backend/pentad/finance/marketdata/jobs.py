"""回填任务编排：全量清单、交易日历、日K、份额、指数日线。

原则：边拉边写(中断不丢已拉数据)、重跑自动跳过已完成区间、
相邻请求限速。所有任务幂等, 可反复执行。
"""

from __future__ import annotations

import math
import time
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

from pentad.core.config import (
    BACKFILL_START_DATE,
    CSINDEX_START_DATE,
    DAILY_FINAL_TIME,
    FETCH_WORKERS,
    INDEX_CODES,
    INDEX_FETCH_SLEEP_SEC,
    KLINE_START_DATE,
)
from pentad.core.db import get_conn
from pentad.finance.calendar.api import get_api as get_calendar_api
from pentad.finance.marketdata import adjustments as adjust_pure
from pentad.finance.marketdata.repositories import adjustments as adjust_repo
from pentad.finance.marketdata.repositories import daily as daily_repo
from pentad.finance.marketdata.repositories import etfs as etf_repo
from pentad.finance.marketdata.repositories import indices as index_repo
from pentad.finance.marketdata.repositories import shares as shares_repo
from pentad.finance.marketdata.sources import adjust as adjust_fetch
from pentad.finance.marketdata.sources import etf_list as list_fetch
from pentad.finance.marketdata.sources import index_kline as index_fetch
from pentad.finance.marketdata.sources import kline as kline_fetch
from pentad.finance.marketdata.sources import realtime as realtime_fetch
from pentad.finance.marketdata.sources import shares as shares_fetch

ADJUST_OVERLAP_TRADING_DAYS = 20

OnProgress = Callable[[int, int, str], None]

PREV_FLOOR_DAY = "2015-01-05"  # 旧回填下限的首个交易日: 起点仍停在这一天的标的是被截断的, 需向前补深
GAP_MIN_BARS = 30  # 区间内缺根数低于此值不值得全量重拉
GAP_RATIO = 0.5  # 缺口占区间交易日槽位过半才算丢失整段历史(货币 ETF 成交稀疏属正常, 不触发)
SHARE_JUMP_SCAN_RATIO = shares_repo.JUMP_SCAN_RATIO  # 单日份额倍率超 1/1.3~1.3 才送甄别


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def final_bar_ready(now: datetime | None = None) -> bool:
    """当日 K 线是否已到终值时刻(16:15): 在此之前拉到的是盘中快照, 之后才是收盘价。"""
    now = now or datetime.now()
    return (now.hour, now.minute) >= DAILY_FINAL_TIME


def _report(on_progress: OnProgress | None, done: int, total: int, msg: str) -> None:
    print(f"[BACKFILL] {done}/{total} {msg}", flush=True)
    if on_progress:
        on_progress(done, total, msg)


def refresh_etf_list() -> dict:
    """全量清单快照入库；返回新增/退市数量与在册总数。"""
    rows = list_fetch.fetch_etf_list()
    if not rows:
        return {
            "total": len(etf_repo.all_codes()),
            "active": len(etf_repo.active_codes()),
            "added": 0,
            "delisted": 0,
            "error": "拉取清单为空",
        }
    added = etf_repo.upsert_list(rows)
    delisted = etf_repo.mark_missing({str(row["code"]) for row in rows})
    return {
        "total": len(etf_repo.all_codes()),
        "active": len(etf_repo.active_codes()),
        "added": added,
        "delisted": delisted,
    }


def refresh_calendar(force: bool = False) -> dict:
    """兼容入口：交易日历刷新已归 modules.calendar。"""
    from pentad.finance.calendar.api import get_api

    return get_api().refresh(force=force)


def _has_hole(earliest: str, latest: str, rows: int, calendar: list[str]) -> bool:
    """区间内实有根数明显少于交易日槽位 → 历史拉取中途被截断, 尾部增量补不回来。"""
    slots = bisect_right(calendar, latest) - bisect_left(calendar, earliest)
    missing = slots - rows
    return missing >= GAP_MIN_BARS and missing > slots * GAP_RATIO


def _daily_ranges(
    code: str,
    stats: dict[str, tuple[str, str, int]],
    today: str,
    calendar: list[str],
    final_ready: bool,
) -> list[tuple[str, str]]:
    """需要的拉取区间: 无历史 / 被旧下限截断 / 区间内明显缺根 → 从最早起点重拉
    (反向分块, 取到上市首日即停); 其余(含上市晚、历史短但完整的标的)只补最新日之后的增量。

    库里已有今天时, 收盘终值时刻(16:15)之后再重拉一次当天: 盘中写入的当天 K 线只是快照,
    必须让「最后一次落库」取到收盘价, 否则节点与当日揭示价会一直对不上。
    """
    if code not in stats:
        return [(KLINE_START_DATE, today)]
    earliest, latest, rows = stats[code]
    if earliest == PREV_FLOOR_DAY or _has_hole(earliest, latest, rows, calendar):
        return [(KLINE_START_DATE, today)]
    start = (datetime.strptime(latest, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    if start > today:
        return [(today, today)] if final_ready else []
    return [(start, today)]


def _audit_start(latest: str | None, end: str, calendar: list[str]) -> str:
    """重叠审计窗口的起点: 最近 20 个交易日, 足够覆盖刚发生的分红/折算。"""
    if not calendar:
        return end
    anchor = latest or end
    idx = bisect_left(calendar, anchor)
    if idx >= len(calendar) or calendar[idx] > anchor:
        idx = max(0, idx - 1)
    return calendar[max(0, idx - ADJUST_OVERLAP_TRADING_DAYS)]


def _raw_bars(code: str, start: str, end: str) -> list[dict]:
    """未复权 OHLCV; 失败不阻断 qfq 落库, 由回填脚本补齐。"""
    try:
        return kline_fetch.fetch_kline(code, start_date=start, end_date=end, fq="") or []
    except Exception as exc:  # noqa: BLE001 - 未复权是辅助口径，失败不应丢 qfq 行情
        print(f"[FETCH] raw_close {code} failed: {type(exc).__name__}: {exc}")
        return []


def _raw_closes(bars: list[dict]) -> dict[str, float]:
    return {
        str(bar["date"])[:10]: float(bar["close"])
        for bar in bars
        if bar.get("date") and bar.get("close") is not None
    }


def _handle_adjust_event(code: str, source_bars: list[dict], stored: list[dict]):
    """重叠窗口发现分红/折算: 可信基准立即套用, 否则排队等全量修复。"""
    event = adjust_pure.infer_overlap_event(source_bars, stored)
    if event is None:
        return None
    conn = get_conn()
    with conn:
        if adjust_repo.is_trusted(conn, code):
            adjust_repo.apply_event(conn, code, event, source="overlap_audit")
        else:
            adjust_repo.upsert_event(conn, code, event, source="overlap_audit", applied=False)
            adjust_repo.upsert_state(
                conn,
                code,
                "unknown",
                "",
                pending_reason="needs_full_repair",
                note=f"overlap event {event.ex_date} {event.kind}",
            )
    print(f"[ADJUST] {code} {event.ex_date} {event.kind} factor={event.factor:.6f} offset={event.offset:.6f}")
    return event


def _mark_full_pull(code: str, end: str) -> None:
    """全历史重拉后, 本地 qfq 就是源基准; 之前的待处理事件已被重拉覆盖。"""
    conn = get_conn()
    with conn:
        revision = adjust_repo.bump_qfq_revision(conn)
        conn.execute(
            "UPDATE etf_adjust_event SET applied_at=datetime('now','localtime'), "
            "applied_factor=factor, applied_offset=offset, basis_version=? "
            "WHERE code=? AND applied_at IS NULL",
            (revision, code),
        )
        adjust_repo.upsert_state(conn, code, "incremental_full_pull", revision, last_audit_end=end)
        from pentad.finance.marketdata.changes import record_change

        first_row = conn.execute("SELECT MIN(date) FROM etf_daily WHERE code=?", (code,)).fetchone()
        repair_from = str(first_row[0])[:10] if first_row and first_row[0] else end
        record_change(
            conn,
            source="price_full_repair",
            repair_from=repair_from,
            code=code,
            change_date=end,
            detail=f"全历史复权基准重拉 qfq_revision={revision}",
        )


def _daily_one(
    code: str,
    stats: dict[str, tuple[str, str, int]],
    today: str,
    calendar: list[str],
    full: bool = False,
    with_raw: bool = True,
) -> int:
    written = 0
    ranges = [(KLINE_START_DATE, today)] if full else _daily_ranges(code, stats, today, calendar, final_bar_ready())
    for start, end in ranges:
        full_pull = start == KLINE_START_DATE
        latest = stats.get(code, (None, None, 0))[1]
        audit_start = _audit_start(latest, end, calendar)
        fetch_start = start if full_pull else min(start, audit_start)
        rows = kline_fetch.fetch_kline(code, start_date=fetch_start, end_date=end)
        raw_bars = _raw_bars(code, fetch_start, end) if with_raw else []
        if not rows and raw_bars and not full_pull:
            # 腾讯对没有复权事件的标的只返回未复权 day（无 qfqday）。前复权最新一根
            # 与未复权收盘恒等，所以只回退最新一根补当日，绝不把 raw 写进历史。
            newest = max(raw_bars, key=lambda bar: str(bar["date"]))
            if str(newest["date"])[:10] >= start:
                rows = [dict(newest)]
                print(f"[FETCH] qfq missing {code}, 最新一根回退未复权 {newest['date']}")
        if not rows:
            continue
        if not full_pull:
            stored = daily_repo.window(code, audit_start, end)
            _handle_adjust_event(code, rows, stored)
            rows_to_write = [row for row in rows if str(row["date"])[:10] >= start]
        else:
            rows_to_write = rows
        raw = _raw_closes(raw_bars)
        for row in rows_to_write:
            value = raw.get(str(row["date"])[:10])
            if value is not None:
                row["raw_close"] = value
        written += daily_repo.upsert_rows(code, rows_to_write)
        if raw:
            daily_repo.update_raw_closes(code, raw)
        if full_pull:
            _mark_full_pull(code, end)
    return written


def backfill_daily(
    on_progress: OnProgress | None = None,
    workers: int = FETCH_WORKERS,
    full: bool = False,
    codes: Sequence[str] | None = None,
    with_raw: bool = True,
) -> dict:
    """全部在册标的日K回填: 多线程并发(请求级全局限速), 已完成区间自动跳过。

    新标的反向分块取到上市首日即停, 通常只需 1 个请求; 已完整的标的每次只补最新一日。
    16:15 之后每次运行都会重拉当天, 保证收盘终值覆盖掉盘中快照。
    full=True 强制每个在册标的重拉全部历史（本地/shadow 数据修复用），并建立可信基准。
    """
    selected = list(codes) if codes is not None else etf_repo.active_codes()
    stats = daily_repo.stats_per_code()
    calendar = get_calendar_api().all_dates()
    today = _today()
    total = len(selected)
    done = 0
    rows_total = 0
    blocked = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_daily_one, code, stats, today, calendar, full, with_raw): code
            for code in selected
        }
        for fut in as_completed(futures):
            code = futures[fut]
            try:
                written = fut.result()
            except kline_fetch.KlineBlocked as e:
                print(f"[BACKFILL] 中止: {e}")
                blocked = True
                for pending in futures:
                    pending.cancel()
                break
            done += 1
            rows_total += written
            _report(on_progress, done, total, f"{code} +{written} 根")
    return {
        "etfs": done,
        "rows": rows_total,
        "blocked": blocked,
        "list_dates": etf_repo.backfill_list_dates(),
    }


def _previous_trading_day(calendar: Sequence[str], day: str) -> str | None:
    idx = bisect_left(calendar, day)
    if idx >= len(calendar) or str(calendar[idx])[:10] != day:
        return None
    return str(calendar[idx - 1])[:10] if idx > 0 else None


def _quote_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _quote_bar(day: str, quote: Mapping[str, object] | None) -> dict | None:
    """把收盘后的批量行情转换为当日日K行；今天 qfq 最新收盘与未复权收盘相等。"""
    if not isinstance(quote, Mapping):
        return None
    stamp = str(quote.get("time") or "")
    price = _quote_number(quote.get("price"))
    if not stamp.startswith(day) or price is None or price <= 0:
        return None
    open_price = _quote_number(quote.get("open"))
    high = _quote_number(quote.get("high"))
    low = _quote_number(quote.get("low"))
    volume = _quote_number(quote.get("volume"))
    high = high if high is not None and high > 0 else price
    low = low if low is not None and low > 0 else price
    return {
        "date": day,
        "open": open_price if open_price is not None and open_price > 0 else price,
        "close": price,
        "high": max(high, price),
        "low": min(low, price),
        "volume": volume,
        "raw_close": price,
    }


def _reconcile_quote_adjustment(
    code: str,
    day: str,
    prev_day: str | None,
    calendar: Sequence[str],
    quote: Mapping[str, object],
    stored_prev_close: float,
):
    """批量行情的调整昨收与本地前收不一致 → 仅对该标的补拉 qfq 重叠窗口推断除权/拆分。"""
    quote_prev = _quote_number(quote.get("prev_close"))
    if quote_prev is None or quote_prev <= 0:
        return None
    tolerance = max(adjust_pure.ABS_TOL, adjust_pure.REL_TOL * abs(stored_prev_close))
    if abs(quote_prev - stored_prev_close) <= tolerance:
        return None
    audit_start = _audit_start(prev_day or day, day, list(calendar))
    source = kline_fetch.fetch_kline(code, start_date=audit_start, end_date=day)
    stored = [
        row
        for row in daily_repo.window(code, audit_start, day)
        if str(row["date"])[:10] < day
    ]
    if not source or not stored:
        print(
            f"[ADJUST] {code} quote prev_close mismatch "
            f"({stored_prev_close:.4f} -> {quote_prev:.4f}) but qfq window missing"
        )
        return None
    return _handle_adjust_event(code, source, stored)


def backfill_daily_close(
    day: str,
    codes: Sequence[str] | None = None,
    *,
    quotes: Mapping[str, Mapping[str, object]] | None = None,
    calendar: Sequence[str] | None = None,
    on_progress: OnProgress | None = None,
) -> dict:
    """盘后日常收盘更新：用一次性批量行情写当日 OHLCV，仅异常除权/拆分才补拉 K 线。

    业务作用：替代逐只拉 20 日 qfq + raw K 线的日常路径，供盘后确认在收盘终值
    就绪后调用。批量行情（腾讯约 100 只/批）一次拿到目标交易日 OHLCV（盘后或次日
    盘前行情仍指向该交易日）；因为前复权最新一根与未复权收盘恒等，直接同时写入
    ``close`` / ``raw_close``。只有批量行情里的 ``prev_close`` 与本地上一交易日收盘
    出现偏差（除权/拆分等公司行为）时，才对异常标的补拉 qfq 重叠窗口执行复权事件
    推断与应用；没有完整历史的新标的回退到 K 线全量回填。批量行情不可用或行情日期
    与目标日不匹配时整体回退旧 K 线路径。
    """
    selected = list(codes or [])
    if not selected:
        return {"etfs": 0, "rows": 0, "blocked": False, "source": "quotes"}
    if quotes is None:
        quotes = realtime_fetch.fetch_quotes(selected, timeout=30.0)
    if not quotes:
        result = backfill_daily(codes=selected, on_progress=on_progress)
        return {**result, "source": "kline_fallback"}
    if calendar is None:
        calendar = get_calendar_api().all_dates()
    conn = get_conn()
    stats = daily_repo.stats_per_code()
    prev_day = _previous_trading_day(calendar, day)
    prev_closes: dict[str, float] = {}
    if prev_day:
        for row in conn.execute(
            "SELECT code, close FROM etf_daily WHERE date=? AND close IS NOT NULL",
            (prev_day,),
        ):
            close = float(row["close"]) if row["close"] is not None else 0.0
            if close > 0:
                prev_closes[str(row["code"])] = close
    bars: list[tuple[str, dict]] = []
    fallback: list[str] = []
    adjustments: list[dict] = []
    for code in selected:
        bar = _quote_bar(day, quotes.get(code))
        if code not in stats:
            if bar is not None:
                fallback.append(code)
            continue
        if bar is None:
            continue
        stored_prev = prev_closes.get(code)
        quote_prev = _quote_number(quotes[code].get("prev_close"))
        if (
            stored_prev is not None
            and quote_prev is not None
            and quote_prev > 0
            and abs(quote_prev - stored_prev)
            > max(adjust_pure.ABS_TOL, adjust_pure.REL_TOL * abs(stored_prev))
        ):
            event = _reconcile_quote_adjustment(
                code,
                day,
                prev_day,
                calendar,
                quotes[code],
                stored_prev,
            )
            if event is not None:
                adjustments.append(
                    {
                        "code": code,
                        "ex_date": event.ex_date,
                        "kind": event.kind,
                        "factor": event.factor,
                        "offset": event.offset,
                    }
                )
        bars.append((code, bar))
    if not bars and not fallback:
        result = backfill_daily(codes=selected, on_progress=on_progress)
        return {**result, "source": "kline_fallback"}
    written = 0
    total = len(bars)
    for index, (code, bar) in enumerate(bars, 1):
        written += daily_repo.upsert_rows(code, [bar])
        if index == total or index % 200 == 0:
            _report(on_progress, index, total, f"{index}/{total} 日线(批量行情)")
    fallback_result: dict | None = None
    if fallback:
        fallback_result = backfill_daily(codes=fallback, on_progress=on_progress)
    total_rows = written + int((fallback_result or {}).get("rows") or 0)
    return {
        "etfs": len(selected),
        "rows": total_rows,
        "blocked": bool((fallback_result or {}).get("blocked")),
        "list_dates": (fallback_result or {}).get("list_dates")
        if fallback_result is not None
        else etf_repo.backfill_list_dates(),
        "source": "quotes",
        "adjustments": adjustments,
        "fallback_codes": len(fallback),
    }


def backfill_shares(on_progress: OnProgress | None = None, recent_days: int = 0, end_date: str | None = None) -> dict:
    """逐交易日回填全市场 ETF 份额(仅写在册标的), 已覆盖日期跳过。

    recent_days > 0 时强制重拉末尾 N 个交易日: 份额 T+1 发布, 昨晚的空结果要在
    次日凌晨补上(全部 upsert, 重拉幂等)。
    """
    days = get_calendar_api().trading_days(BACKFILL_START_DATE, end_date or _today())
    existing = shares_repo.existing_dates()
    known = set(etf_repo.active_codes())
    todo = [d for d in days if d not in existing]
    if recent_days > 0 and days:
        todo = sorted(set(todo) | set(days[-recent_days:]))
    written = 0
    for i, d in enumerate(todo, 1):
        got = shares_fetch.fetch_shares_for_date(d)
        written += shares_repo.upsert_day(d, got, known)
        if i % 20 == 0 or i == len(todo):
            _report(on_progress, i, len(todo), f"{d} 累计{written}条")
    return {"days": len(todo), "rows": written}


def _detect_one(code: str, jumps: list[dict]) -> tuple[str, list[dict], dict[str, int]]:
    """单个标的的折算甄别: 本地取窗口内前复权, 必要时抓一次未复权, 返回待写事件与计数。"""
    conn = get_conn()
    start, end = adjust_fetch.fetch_window([j["date"] for j in jumps])
    qfq = {
        r["date"]: r["close"]
        for r in conn.execute(
            "SELECT date, close FROM etf_daily WHERE code = ? AND date BETWEEN ? AND ?", (code, start, end)
        )
    }
    todo = [j for j in jumps if adjust_fetch.has_edge_samples(qfq, j["date"])]
    stats = {"split": 0, "flow": 0, "no_history": len(jumps) - len(todo), "unknown": 0}
    events: list[dict] = []
    if not todo:
        return code, events, stats
    raw_start, raw_end = adjust_fetch.fetch_window([j["date"] for j in todo])
    raw = adjust_fetch.fetch_raw_bars(code, raw_start, raw_end)
    for jump in todo:
        method = adjust_fetch.classify(raw, qfq, jump["date"])
        if method is None:
            stats["unknown"] += 1
            continue
        stats[method] += 1
        events.append({"code": code, "date": jump["date"], "ratio": jump["ratio"], "method": method})
    return code, events, stats


def detect_share_conversions(
    on_progress: OnProgress | None = None,
    workers: int = FETCH_WORKERS,
    since: str | None = None,
) -> dict:
    """甄别份额整倍跳变: 折算/合并 vs 真实申赎, 结果写 etf_share_scale(幂等增量)。

    每个标的一次未复权区间抓取, 与前复权比值对照; 多线程并发(请求级全局限速),
    写库留在主线程。本地无前史的跳变(上市首日即跳变)无法判定, 直接跳过并计入
    no_history, 不浪费网络请求。since 用于日常任务只看新发生日，避免反复扫描
    历史无法判定的边界跳变。
    """
    done = {(e["code"], e["date"]) for e in shares_repo.scale_events()}
    grouped: dict[str, list[dict]] = {}
    for jump in shares_repo.jump_candidates(SHARE_JUMP_SCAN_RATIO):
        if since and str(jump["date"])[:10] < since:
            continue
        if (jump["code"], jump["date"]) not in done:
            grouped.setdefault(jump["code"], []).append(jump)
    counts = {"codes": len(grouped), "split": 0, "flow": 0, "no_history": 0, "unknown": 0}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_detect_one, code, jumps): code for code, jumps in grouped.items()}
        for processed, future in enumerate(as_completed(futures), 1):
            code, events, stats = future.result()
            shares_repo.upsert_scales(events)
            for key in ("split", "flow", "no_history", "unknown"):
                counts[key] += stats[key]
            _report(on_progress, processed, len(grouped), f"{code} {len(events)} 条已甄别")
    return counts


def _index_start(stats: dict[str, tuple[str, str, int]], code: str, today: str) -> str | None:
    """增量起点: 无历史→全历史; 已到最新→None(跳过)。"""
    if code not in stats:
        return CSINDEX_START_DATE
    last = stats[code][1]
    start = (datetime.strptime(last, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    return start if start <= today else None


def backfill_index(on_progress: OnProgress | None = None) -> dict:
    """中证官方指数日线回填(全历史/增量); 单指数失败只记录不中断。"""
    stats = index_repo.stats_per_code()
    today = _today()
    total = len(INDEX_CODES)
    rows_total = 0
    for i, code in enumerate(INDEX_CODES, 1):
        start = _index_start(stats, code, today)
        if start is not None:
            name, rows = index_fetch.fetch_index_daily(code, start_date=start)
            rows_total += index_repo.upsert_rows(code, name, rows)
            time.sleep(INDEX_FETCH_SLEEP_SEC)
        _report(on_progress, i, total, f"{code} {start or '已是最新'}")
    return {"indices": total, "rows": rows_total}


ADJUST_AUDIT_WINDOW_DAYS = 120
ADJUST_AUDIT_LIMIT = 120


def audit_adjustments(
    on_progress: OnProgress | None = None,
    limit: int = ADJUST_AUDIT_LIMIT,
    window_days: int = ADJUST_AUDIT_WINDOW_DAYS,
) -> dict:
    """轮转抽查复权事件: 每次挑最近 7 天未审计的 active code, 抓 120 天窗口。

    只处理最近一次事件; 更老的/多段的历史交给 repair_qfq 全量修复。不可信基准
    只排队, 不增量套用。
    """
    conn = get_conn()
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    codes = [
        str(row["code"])
        for row in conn.execute(
            "SELECT e.code FROM etfs e WHERE e.status='active' AND NOT EXISTS ("
            " SELECT 1 FROM etf_adjust_state s WHERE s.code=e.code AND s.last_audit_at>=?"
            ") ORDER BY e.code LIMIT ?",
            (cutoff, limit),
        )
    ]
    calendar = get_calendar_api().all_dates()
    stats = daily_repo.stats_per_code()
    counts = {"codes": len(codes), "events": 0, "errors": 0}
    for i, code in enumerate(codes, 1):
        try:
            latest = stats.get(code, (None, None, 0))[1]
            if not latest:
                continue
            if calendar:
                idx = bisect_left(calendar, latest)
                start = calendar[max(0, idx - window_days)]
            else:
                start = (datetime.strptime(latest, "%Y-%m-%d") - timedelta(days=window_days * 2)).strftime("%Y-%m-%d")
            source = kline_fetch.fetch_kline(code, start_date=start, end_date=latest, fq="qfq")
            stored = daily_repo.window(code, start, latest)
            if source and stored:
                _handle_adjust_event(code, source, stored)
                if adjust_repo.pending_events(conn, code):
                    counts["events"] += 1
            with conn:
                adjust_repo.touch_audit(conn, code, latest)
        except Exception as exc:  # noqa: BLE001 - 单只失败不终止轮转
            counts["errors"] += 1
            print(f"[ADJUST] audit {code} failed: {type(exc).__name__}: {exc}")
        _report(on_progress, i, len(codes), f"{code} 复权审计")
    return counts


JOB_FNS: dict[str, Callable[..., dict]] = {
    "refresh_etf_list": refresh_etf_list,
    "refresh_calendar": refresh_calendar,
    "backfill_daily": backfill_daily,
    "backfill_shares": backfill_shares,
    "backfill_index": backfill_index,
    "detect_share_conversions": detect_share_conversions,
    "audit_adjustments": audit_adjustments,
}

# 带进度回调的任务: 各任务签名不同, 在编排层显式分发, 路由层只认任务名。
_PROGRESS_JOBS: dict[str, Callable[..., dict]] = {
    "backfill_daily": backfill_daily,
    "backfill_shares": backfill_shares,
    "backfill_index": backfill_index,
    "detect_share_conversions": detect_share_conversions,
    "audit_adjustments": audit_adjustments,
}

