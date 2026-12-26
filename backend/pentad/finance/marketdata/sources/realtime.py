"""腾讯实时行情(二级市场现价), 供周度当周盯盘使用。

`qt.gtimg.cn/q=` 支持一次批量查询数十只标的, 返回 GBK 文本、字段以 `~` 分隔。
这里只有二级市场成交价, **没有 IOPV/参考净值**, 前端必须标注为"现价"而不是净值。

盘中 60 秒快照轮询用短 TTL 缓存合并并发请求; 上游异常时沿用旧缓存或返回空, 不抛错。
冷缓存下同一批次只允许一个上游任务在途(单飞), 所有请求线程共用固定数量的守护线程;
上游超时/SSL 失败后熔断一个冷却窗口, 期间只读旧缓存, 避免请求线程被卡死或重复打满腾讯。
"""

from __future__ import annotations

import queue
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import Future
from datetime import datetime
from functools import partial
from typing import Union

from pentad.core.config import (
    HTTP_TIMEOUT,
    QUOTE_BATCH_SIZE,
    QUOTE_BATCH_WORKERS,
    QUOTE_CACHE_TTL_SEC,
    QUOTE_FAIL_COOLDOWN_SEC,
)

QUOTE_URL = "https://qt.gtimg.cn/q={symbols}"
TRADING_SESSIONS = (((9, 15), (11, 30)), ((13, 0), (15, 0)))  # 连续竞价(含开盘集合竞价段)

# 腾讯返回字段下标(按 `~` 切分后), 其余字段(买卖五档等)本系统不用。
_IDX_NAME = 1
_IDX_CODE = 2
_IDX_PRICE = 3
_IDX_PREV_CLOSE = 4
_IDX_OPEN = 5
_IDX_VOLUME = 6
_IDX_TIME = 30
_IDX_CHANGE = 31
_IDX_PCT = 32
_IDX_HIGH = 33
_IDX_LOW = 34
_IDX_AMOUNT_WAN = 37

Quote = dict[str, Union[float, str, None]]

_CACHE: dict[str, tuple[float, Quote]] = {}
_lock = threading.Lock()

# 单飞 + 熔断: 同一批次只允许一个上游任务, 上游失败后冷却期内不再触网。
_INFLIGHT: dict[tuple[str, ...], Future] = {}
_inflight_lock = threading.Lock()
_fail_lock = threading.Lock()
_FAIL_UNTIL = 0.0
# 队列上限要覆盖一次全市场冷拉(约 1900 只 / 100 = 19 批), 太小会静默丢掉尾部批次。
_TASK_QUEUE: queue.Queue = queue.Queue(maxsize=QUOTE_BATCH_WORKERS * 8)
_workers_started = False


def _open_circuit() -> None:
    global _FAIL_UNTIL
    with _fail_lock:
        _FAIL_UNTIL = time.time() + QUOTE_FAIL_COOLDOWN_SEC


def _circuit_open() -> bool:
    with _fail_lock:
        return time.time() < _FAIL_UNTIL


def _reset_circuit() -> None:
    global _FAIL_UNTIL
    with _fail_lock:
        _FAIL_UNTIL = 0.0


def _worker() -> None:
    """固定数量的守护线程消费抓取任务; 守护属性保证上游卡死也不阻塞进程退出。"""
    while True:
        key, future = _TASK_QUEUE.get()
        try:
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(_fetch_batch(list(key)))
            except Exception as error:  # 上游抖动: 交给调用方回退旧缓存
                _open_circuit()
                future.set_exception(error)
        finally:
            _TASK_QUEUE.task_done()


def _start_workers() -> None:
    global _workers_started
    with _inflight_lock:
        if _workers_started:
            return
        for index in range(QUOTE_BATCH_WORKERS):
            threading.Thread(target=_worker, name=f"quote-fetch-{index}", daemon=True).start()
        _workers_started = True


def _finish(key: tuple[str, ...], future: Future) -> None:
    """任务完成(包括调用方已超时之后): 清在途标记, 把结果写入缓存供下一轮命中。"""
    with _inflight_lock:
        if _INFLIGHT.get(key) is future:
            _INFLIGHT.pop(key, None)
    try:
        fresh = future.result()
    except Exception:
        return
    stamp = time.time()
    with _lock:
        for code, quote in fresh.items():
            _CACHE[code] = (stamp, quote)


def _market_prefix(code: str) -> str:
    if code == "000300":  # 沪深300指数: 与 ETF 共用同一套现价解析
        return "sh"
    if code.startswith(("51", "52", "56", "58")):
        return "sh"
    if code.startswith(("15", "16")):
        return "sz"
    raise ValueError(f"无法识别的场内基金代码段: {code}")


def _f(raw: str) -> float | None:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _fmt_time(raw: str) -> str | None:
    if len(raw) < 14 or not raw.isdigit():
        return None
    return f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]} {raw[8:10]}:{raw[10:12]}:{raw[12:14]}"


def is_trading_time(now: datetime | None = None) -> bool:
    """周一至周五的连续竞价时段; 只判断时钟, 法定节假日由调用方叠加交易日历排除。"""
    cur = now or datetime.now()
    if cur.weekday() >= 5:
        return False
    minutes = cur.hour * 60 + cur.minute
    return any(
        start_h * 60 + start_m <= minutes < end_h * 60 + end_m
        for (start_h, start_m), (end_h, end_m) in TRADING_SESSIONS
    )


def _parse_line(line: str) -> tuple[str, Quote] | None:
    """解析 `v_sh510300="..."` 单行; 停牌/无效标的(现价<=0)直接丢弃。"""
    if "=" not in line:
        return None
    payload = line.split("=", 1)[1].strip().rstrip(";").strip('"')
    fields = payload.split("~")
    if len(fields) <= _IDX_AMOUNT_WAN:
        return None
    price = _f(fields[_IDX_PRICE])
    if price is None or price <= 0:
        return None
    pct = _f(fields[_IDX_PCT])
    return fields[_IDX_CODE], {
        "name": fields[_IDX_NAME] or None,
        "price": price,
        "prev_close": _f(fields[_IDX_PREV_CLOSE]),
        "open": _f(fields[_IDX_OPEN]),
        "high": _f(fields[_IDX_HIGH]),
        "low": _f(fields[_IDX_LOW]),
        "change": _f(fields[_IDX_CHANGE]),
        "pct": None if pct is None else round(pct / 100, 6),  # 统一成小数, 与其它收益字段口径一致
        "volume": _f(fields[_IDX_VOLUME]),
        "amount_wan": _f(fields[_IDX_AMOUNT_WAN]),
        "time": _fmt_time(fields[_IDX_TIME]),
    }


def _fetch_batch(codes: list[str], timeout: float | None = None) -> dict[str, Quote]:
    symbols = []
    for code in codes:
        try:
            symbols.append(f"{_market_prefix(code)}{code}")
        except ValueError:
            continue
    if not symbols:
        return {}
    url = QUOTE_URL.format(symbols=urllib.parse.quote(",".join(symbols), safe=","))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
    with urllib.request.urlopen(req, timeout=timeout or HTTP_TIMEOUT) as resp:
        text = resp.read().decode("gbk", errors="replace")
    quotes: dict[str, Quote] = {}
    for line in text.split(";"):
        parsed = _parse_line(line.strip())
        if parsed is not None:
            quotes[parsed[0]] = parsed[1]
    return quotes


def fetch_quotes(codes: list[str], timeout: float | None = None) -> dict[str, Quote]:
    """批量取实时行情; 非法代码跳过, 上游失败回退旧缓存, 全部失败返回空字典。

    timeout 是**调用方等待上游的总预算**(默认 HTTP_TIMEOUT), 不是 socket 超时:
    到点立即返回已有缓存/空结果, 后台任务继续完成并回填缓存, 避免请求线程被 DNS/SSL 卡死。
    """
    wanted = list(dict.fromkeys(code for code in codes if code))
    if not wanted:
        return {}
    budget = timeout if timeout is not None else HTTP_TIMEOUT
    now = time.time()
    missing: list[str] = []
    with _lock:
        for code in wanted:
            hit = _CACHE.get(code)
            if hit is None or now - hit[0] >= QUOTE_CACHE_TTL_SEC:
                missing.append(code)

    if missing and not _circuit_open():
        _start_workers()
        futures: list[tuple[tuple[str, ...], Future]] = []
        skipped = False
        batches = [missing[i : i + QUOTE_BATCH_SIZE] for i in range(0, len(missing), QUOTE_BATCH_SIZE)]
        with _inflight_lock:
            for batch in batches:
                key = tuple(batch)
                future = _INFLIGHT.get(key)
                if future is None or future.done():
                    future = Future()
                    # 回调必须在入队前挂好: 任务完成太快时 add_done_callback 会同步执行,
                    # 若此时仍持有 _inflight_lock 会自锁。
                    future.add_done_callback(partial(_finish, key))
                    _INFLIGHT[key] = future
                    try:
                        _TASK_QUEUE.put_nowait((key, future))
                    except queue.Full:
                        _INFLIGHT.pop(key, None)
                        skipped = True
                        _open_circuit()
                        continue
                futures.append((key, future))

        deadline = time.monotonic() + budget
        failed = False
        for _, future in futures:
            remaining = max(0.0, deadline - time.monotonic())
            try:
                fresh = future.result(timeout=remaining)
            except Exception:
                failed = True
                continue
            stamp = time.time()
            with _lock:
                for code, quote in fresh.items():
                    _CACHE[code] = (stamp, quote)
        if failed or skipped:
            _open_circuit()
        elif futures:
            _reset_circuit()

    with _lock:
        return {code: _CACHE[code][1] for code in wanted if code in _CACHE}
