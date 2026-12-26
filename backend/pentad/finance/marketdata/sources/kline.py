"""腾讯日K线拉取(前复权), 新浪降级, 日期区间自动分块。

腾讯日期区间接口单次响应上限约 640~700 根, 历史回填必须分块,
否则大区间只返回最近 640 根导致中间段永久缺口(Resonance 曾踩坑)。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import datetime, timedelta

from pentad.core.config import (
    HTTP_TIMEOUT,
    KLINE_CACHE_TTL_SEC,
    KLINE_FAIL_COOLDOWN_SEC,
    KLINE_LIMIT,
    KLINE_URLS,
    KLINE_URLS_RANGE,
    SINA_KLINE_URL,
)

RANGE_CHUNK_NATURAL_DAYS = 850  # 每块自然日跨度(≈600 交易日, 低于接口单次上限)
RANGE_CHUNK_LIMIT = 650
MAX_CONSECUTIVE_FAIL = 25  # 腾讯批量抓取超出阈值即判定限流, 中止本轮(增量重跑自动续)
REQUEST_INTERVAL_SEC = 0.2  # 全局最小请求间隔(多线程共享), 压住腾讯的批量限流阈值

_CACHE: dict[tuple, tuple[float, list[dict] | None]] = {}
_streak = 0
_pace_lock = threading.Lock()
_last_request = 0.0


class KlineBlocked(RuntimeError):
    """上游连续失败(疑似 IP 限流): 本轮应停止抓取, 间隔一段时间后增量重跑。"""


def _pace() -> None:
    """全局节流: 多线程并发时保证任意两次请求的发起间隔不小于 REQUEST_INTERVAL_SEC。"""
    global _last_request
    with _pace_lock:
        wait = _last_request + REQUEST_INTERVAL_SEC - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()


def _market_prefix(code: str) -> str:
    if code.startswith(("51", "52", "56", "58")):
        return "sh"
    if code.startswith(("15", "16")):
        return "sz"
    raise ValueError(f"无法识别的场内基金代码段: {code}")


def _lookup(key: tuple) -> tuple[bool, list[dict] | None]:
    """缓存查找: 返回 (是否命中, 数据)。命中且数据为 None 表示失败冷却期(按空结果返回)。"""
    hit = _CACHE.get(key)
    if hit is None:
        return False, None
    ts, data = hit
    age = time.time() - ts
    if data is None:
        return age < KLINE_FAIL_COOLDOWN_SEC, None
    if age < KLINE_CACHE_TTL_SEC:
        return True, data
    _CACHE.pop(key, None)
    return False, None


def _iter_windows_desc(start_date: str, end_date: str) -> list[tuple[str, str]]:
    """从 end 向前切块, 按时间倒序返回; 配合"取到上市首日即停"只需最少的请求。"""
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    windows: list[tuple[str, str]] = []
    cur_end = end
    while cur_end >= start:
        cur_start = max(start, cur_end - timedelta(days=RANGE_CHUNK_NATURAL_DAYS - 1))
        windows.append((cur_start.strftime("%Y-%m-%d"), cur_end.strftime("%Y-%m-%d")))
        cur_end = cur_start - timedelta(days=1)
    return windows


def _parse_tencent_rows(symbol: str, data: dict, fq: str = "qfq") -> list[dict]:
    node = data.get("data", {}).get(symbol, {})
    adjusted_key = {"qfq": "qfqday", "hfq": "hfqday"}.get(fq)
    if adjusted_key:
        # 复权请求绝不能退回未复权的 day, 否则 qfq 列会悄悄变成 raw。
        rows = node.get(adjusted_key) or []
        if not rows:
            print(f"[FETCH] qfq missing {symbol} ({adjusted_key})")
    else:
        rows = node.get("day") or []
    result = []
    for r in rows:
        if len(r) < 6 or not r[0]:
            continue
        result.append(
            {
                "date": r[0],
                "open": float(r[1]),
                "close": float(r[2]),
                "high": float(r[3]),
                "low": float(r[4]),
                "volume": float(r[5]),
            }
        )
    return result


def _fetch_tencent(symbol: str, urls: tuple[str, ...], fq: str = "qfq") -> list[dict] | None:
    """按序尝试等价入口; 全部失败才计入连续失败数。"""
    global _streak
    last_error: Exception | None = None
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            _pace()
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_error = e
            continue
        _streak = 0
        return _parse_tencent_rows(symbol, data, fq) or None
    _streak += 1
    print(f"[FETCH] kline {symbol} failed({_streak}): {last_error}")
    return None


def _fetch_sina(symbol: str, limit: int) -> list[dict] | None:
    """新浪日线(未复权): 腾讯不可达时的降级源, 不支持日期区间。"""
    url = SINA_KLINE_URL.format(symbol=symbol, limit=limit)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[FETCH] kline sina {symbol} failed: {e}")
        return None
    if not isinstance(data, list) or not data:
        return None
    rows = [
        {
            "date": r["day"],
            "open": float(r["open"]),
            "close": float(r["close"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "volume": float(r["volume"]),
        }
        for r in data
        if r.get("day")
    ]
    return rows or None


def fetch_kline(
    code: str,
    limit: int = KLINE_LIMIT,
    start_date: str | None = None,
    end_date: str | None = None,
    fq: str = "qfq",
) -> list[dict]:
    """拉取日K线(默认前复权)。带日期时从最新往前分块, 取到上市首日即停; 失败冷却防重试风暴。"""
    key = (code, limit, start_date, end_date, fq)
    hit, cached = _lookup(key)
    if hit:
        return cached or []

    symbol = _market_prefix(code) + code
    if start_date or end_date:
        s = start_date or "2000-01-01"
        e = end_date or datetime.now().strftime("%Y-%m-%d")
        merged: list[dict] = []
        for ws, we in _iter_windows_desc(s, e):
            if _streak >= MAX_CONSECUTIVE_FAIL:
                raise KlineBlocked(f"连续失败 {_streak} 次, 疑似限流; 停止本轮, 稍后增量重跑")
            urls = tuple(
                t.format(symbol=symbol, start=ws, end=we, limit=RANGE_CHUNK_LIMIT, fq=fq) for t in KLINE_URLS_RANGE
            )
            raw = _fetch_tencent(symbol, urls, fq) or []
            merged.extend(b for b in raw if ws <= b["date"] <= we)
            # 接口按 end 返回最近 limit 根: 不足 limit 且首根晚于窗口起点 = 已到上市首日
            if not raw or (len(raw) < RANGE_CHUNK_LIMIT and raw[0]["date"] > ws):
                break
        seen: set[str] = set()
        result: list[dict] = []
        for r in sorted(merged, key=lambda x: x["date"]):
            if r["date"] in seen:
                continue
            seen.add(r["date"])
            result.append(r)
        _CACHE[key] = (time.time(), result)
        return result

    urls = tuple(t.format(symbol=symbol, limit=limit, fq=fq) for t in KLINE_URLS)
    bars = _fetch_tencent(symbol, urls, fq)
    if bars is None and fq == "":
        # 新浪只有未复权日线; 复权请求不能用它兜底。
        bars = _fetch_sina(symbol, limit)
    _CACHE[key] = (time.time(), bars if bars else None)
    return bars or []
