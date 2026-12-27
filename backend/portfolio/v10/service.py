"""读取经过实测对账的 V10 基线与独立增量日志。页面读取只读，后台巡检与手动触发共用增量路径。
完整性失败时不覆盖最后成功的输入，后台重启后按原始日记录继续回放。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import threading
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from base.config import REFRESH_MIN_INTERVAL_SEC, WORKSPACE
from base.fetch import v10
from base.store.v10_sources import local_inputs
from portfolio.analysis.focus.domestic.observations import endpoint
from portfolio.analysis.research.ranks import audit_ranks
from portfolio.v10 import peers
from portfolio.v10.analysis.follow import follow
from portfolio.v10.analysis.inputs import CHINA, INDEX, extend, window
from portfolio.v10.analysis.leader import build
from portfolio.v10.analysis.model import CORE, FROZEN, NAMES, Replay, replay
from portfolio.v10.analysis.r32 import build_candidate
from portfolio.v10.analysis.report import report

BASE = Path(__file__).parent / "data" / "v10.json.gz"
DIGEST = "3f3fcecb2015a759a24d680413de612445c67f4c02443241a54224ae1a34fc24"
ROOT = WORKSPACE / "v10"
LOCK = threading.RLock()
WRITER = threading.Lock()
BATCH = 10
_last_fetch = float("-inf")


@lru_cache(maxsize=1)
def _seed() -> dict:
    raw = BASE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("V10 冻结行情摘要不符")
    seed = json.loads(gzip.decompress(raw))
    audit_ranks(seed["ranks"], seed["market"])
    return seed


def _context() -> tuple[list[str], dict, dict]:
    now = datetime.now(CHINA)
    db = local_inputs(FROZEN, now.date().isoformat())
    days = sorted(set(_seed()["calendar"]) | {d for d in db.get("days", []) if d > _seed()["calendar"][-1]})
    return days, window(days, now), db


def _rows() -> list[dict]:
    rows = list(_seed()["tail"])
    for file in sorted(ROOT.glob("*.json")):
        payload = file.read_bytes()
        if hashlib.sha256(payload).hexdigest() != file.stem.split("_")[-1]:
            raise ValueError("V10 日记录摘要不符")
        rows.append(json.loads(payload))
    return rows


@lru_cache(maxsize=1)
def _load(end_date: str, calendar: tuple[str, ...]) -> tuple[Replay, dict]:
    rows = [r for r in _rows() if r["date"] <= end_date]
    history = replay(extend(_seed(), rows, list(calendar)))
    if history.book["dates"][-1] != end_date:
        raise ValueError("数据截止日不一致")
    return history, {**report(history), "observed": rows[-1]["seen"]}


def _leader(r: Replay, extra: list[dict] | None = None, *, candidate: bool = False) -> Replay:
    template = (build_candidate if candidate else build)(r, peers.history(ROOT, r.calendar, extra))
    return follow(template, r.calendar[0], r.initial)[0]


@lru_cache(maxsize=4)
def _new(end: str, days: tuple[str, ...], candidate: bool = False) -> tuple[Replay, dict]:
    base, summary = _load(end, days)
    r = _leader(base, candidate=candidate)
    return r, {**report(r), "observed": summary["observed"]}


def current(leader: bool = False, *, candidate: bool = False) -> tuple[Replay, dict, dict]:
    with LOCK:
        days, clock, _ = _context()
        end = _rows()[-1]["date"]
        r, report_data = _new(end, tuple(days), True) if candidate else (_new if leader else _load)(end, tuple(days))
        return r, report_data, clock


def _check_previous(row: dict, prices: dict, events: dict, db: dict) -> None:
    """增量以相邻已存日为锚点。复核报价与新增除息，防止供应商静默改写历史。"""
    d = row["date"]
    for c, quote in row["quotes"].items():
        if prices[c].get(d) != quote:
            raise ValueError(f"{c} {d} 前一交易日行情缺失或发生修订")
        if c != INDEX and events[c].get(d) != row["events"].get(c):
            raise ValueError(f"{c} {d} 前一交易日分红发生修订")
    for c, old in row["shares"].items():
        # 共用库保留四位亿份，交易所原始份额精度更高
        stored = db.get("shares", {}).get(row["previous"], {}).get(c)
        if stored is not None and round(stored, 4) != round(old, 4):
            raise ValueError(f"{c} 已用份额发生修订，请核实")


def _collect(missing: list[str], anchor: dict, db: dict) -> list[dict]:
    prev = anchor["date"]
    start, last = missing[0], missing[-1]
    turns = db.get("turnover", {})
    if not all(turns.get(d) for d in missing):
        turns.update(v10.turnover(start, last))
    margins = db.get("margin", {})
    if not all(margins.get(d) for d in [prev, *missing[:-1]]):
        margins.update(v10.financing())
    prices = {}
    events = {}
    for c in (*NAMES, INDEX):
        prices[c] = v10.quotes(c, prev, last)
        if not prices[c]:
            raise ValueError(f"{c} 双源行情不可用，稍后重试")
        if c != INDEX:
            payments = v10.actions(c)
            if payments is None:
                raise ValueError(f"{c} 分红日历不可用")
            events[c] = payments
    _check_previous(anchor, prices, events, db)
    rows: list[dict] = []
    for d in missing:
        shares = {c: db.get("shares", {}).get(prev, {}).get(c) for c in CORE}
        if not all(shares.values()):
            shares = v10.shares(endpoint(prev), prev, tuple(CORE))
        if not shares or not turns.get(d) or not margins.get(prev) or not all(d in x for x in prices.values()):
            if rows:
                break
            raise ValueError(f"{d} 行情、成交额或 {prev} 份额与融资未齐")
        rows.append(
            {
                "date": d,
                "previous": prev,
                "quotes": {c: x[d] for c, x in prices.items()},
                "shares": shares,
                "turnover": turns[d],
                "margin": margins[prev],
                "events": {c: x[d] for c, x in events.items() if d in x},
                "seen": datetime.now(CHINA).isoformat(),
            }
        )
        prev = d
    return rows


def _unchanged(old: dict, new: dict) -> None:
    for key in ("ledger", "trades", "missed", "attempts", "nav"):
        if new[key][: len(old[key])] != old[key]:
            raise ValueError("历史账本发生变化，拒绝覆盖")


def _update() -> dict:
    global _last_fetch
    days, clock, db = _context()
    rows = _rows()
    last = rows[-1]["date"]
    target = clock["expected"]
    missing = [d for d in days if last < d <= target][:BATCH] if target else []
    known = {p.name[:10] for p in (ROOT / "peers").glob("*.json")}
    gaps = [d for d in days if peers.LAST < d <= last and d not in known]
    if not missing and not gaps:
        return {"message": clock["blocked"] or "已覆盖最近收盘日，无需更新", "asof": last}
    if time.monotonic() - _last_fetch < REFRESH_MIN_INTERVAL_SEC:
        raise ValueError("正在冷却，请两分钟后再试")
    _last_fetch = time.monotonic()
    old = _load(last, tuple(days))[0]
    if gaps:
        extra = peers.collect(ROOT, old.calendar, BATCH)
        peers.publish(ROOT / "peers", extra)
        return {"message": f"补齐 {len(extra)} 日宽基观察行情", "asof": last, "partial": True}
    incoming = _collect(missing, rows[-1], db)
    candidate = replay(extend(_seed(), rows + incoming, days))
    _unchanged(old.book, candidate.book)
    extra = peers.collect(ROOT, candidate.calendar, BATCH)
    _unchanged(_new(last, tuple(days))[0].book, _leader(candidate, extra).book)
    _unchanged(_new(last, tuple(days), True)[0].book, _leader(candidate, extra, candidate=True).book)
    with LOCK:
        peers.publish(ROOT / "peers", extra)
        peers.publish(ROOT, incoming)
    end = incoming[-1]["date"]
    return {"message": f"已补齐 {len(incoming)} 日，最新 {end}", "asof": end, "partial": end != target}


def refresh() -> dict:
    if not WRITER.acquire(blocking=False):
        raise ValueError("组合行情更新中，请稍后再试")
    try:
        return _update()
    finally:
        WRITER.release()
