from __future__ import annotations

import json
import os
import pickle
import threading
import time
from collections.abc import Callable

from base.config import DB_PATH
from value import cache, store
from value.config import (
    IDLE_YIELD_PCT,
    RULES_VERSION,
    SCHEMA_VERSION,
)
from value.valuation import _inputs_from_db, evaluate

_CACHE: dict = {"ts": 0.0, "data": None}
# 数据仅随抓取/重建任务变化(任务完成会主动失效), 故 TTL 可拉长到 1 小时, 避免反复重算 ~30s 回测
_CACHE_TTL = 3600
_COMPUTING: dict = {"lock": threading.Lock(), "cond": None}  # single-flight: 冷启动只算一次, 并发请求等结果
_INPUTS_LOCK = threading.Lock()  # 冷启动只加载一次, 避免并发各自重读 200MB 库
STATE_FILE = DB_PATH.parent / "value_state.json"  # 回测状态落盘: 重启后磁盘预热秒开
INPUTS_FILE = DB_PATH.parent / "value_inputs.pkl"  # 底层数据集落盘: 避免每次重启重读 200MB 库(~40s)
_INPUTS_FMT = 3  # inputs.pkl 结构版本: 3=kline+pe 均紧凑视图(2=仅kline, 1=全dict); 不匹配则丢弃重建


def _inputs() -> dict:
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["data"]
    with _INPUTS_LOCK:
        now = time.time()
        if _CACHE["data"] is not None and now - _CACHE["ts"] < _CACHE_TTL:
            return _CACHE["data"]
        data = _load_inputs_disk()
        if data is None:
            data = _inputs_from_db()
            _save_inputs_disk(data)
        _CACHE.update(ts=time.time(), data=data)
        return data


def _save_inputs_disk(data: dict) -> None:
    try:
        with open(INPUTS_FILE, "wb") as f:
            pickle.dump({"fp": _fingerprint(), "fmt": _INPUTS_FMT, "data": data}, f, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as e:
        print(f"[value] persist inputs failed: {type(e).__name__} {e}")


def _load_inputs_disk() -> dict | None:
    try:
        with open(INPUTS_FILE, "rb") as f:
            d = pickle.load(f)
        return d["data"] if d.get("fp") == _fingerprint() and d.get("fmt") == _INPUTS_FMT else None
    except Exception:
        return None


def _compute_state(start: str, idle_yield: float) -> dict:
    return evaluate(_inputs(), start, idle_yield)


_POOL_CACHE: dict = {"ts": 0.0, "data": None}
_ACTIVE_POOL_CACHE: dict = {"ts": 0.0, "data": None}
_STOCK_CACHE: dict = {"ts": 0.0, "fp": None, "data": {}}  # 个股独立回测结果缓存(按数据指纹失效)
_STATE_CACHE: dict = {"ts": 0.0, "key": None, "data": None}


def _fingerprint() -> str:
    """数据指纹: 口径版本+最新K线日+样本数+池重建日+未迁移行数, 变化则落盘状态作废。
    未迁移行数必须入指纹: 双价迁移重写个股内部数据但不改最新日/样本数,
    缺了它会让迁移前的空 inputs 缓存被误判有效(实测踩坑)。"""
    latest = store.latest_kline_dates()
    pool_date, _ = store.latest_pool()
    return f"s{SCHEMA_VERSION}|{max(latest.values()) if latest else ''}|{len(latest)}|{pool_date or ''}|m{len(store.codes_missing_adj())}"


def _persist_state(key: tuple, st: dict) -> None:
    if not st.get("ready"):
        return
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {"fp": _fingerprint(), "key": list(key), "rules": RULES_VERSION, "state": st}, f, ensure_ascii=False
            )
    except Exception as e:
        print(f"[value] persist state failed: {type(e).__name__} {e}")


def _load_persisted() -> tuple[tuple, dict] | None:
    """启动时从磁盘恢复回测状态(指纹匹配才用), 避免重启后首访等 ~30s。"""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("fp") != _fingerprint() or d.get("rules") != RULES_VERSION or not d.get("state", {}).get("ready"):
            return None
        return tuple(d["key"]), d["state"]
    except Exception:
        return None


def _invalidate() -> None:
    """数据任务完成后调用: 清空各级缓存并后台重算, 下个请求直接命中。"""
    _CACHE.update(ts=0.0, data=None)
    _STATE_CACHE.update(ts=0.0, key=None, data=None)
    _POOL_CACHE.update(ts=0.0, data=None)
    _ACTIVE_POOL_CACHE.update(ts=0.0, data=None)
    _STOCK_CACHE.update(ts=0.0, fp=None, data={})
    if not _BACKGROUND_DISABLED:
        threading.Thread(target=lambda: _live_state(), daemon=True).start()


_BACKGROUND_DISABLED = os.environ.get("VALUE_NO_PREWARM") == "1"  # 测试环境禁用后台预热/重算
cache.register(_invalidate)


def _prewarm(value_pool: Callable[[], dict]) -> None:
    """启动预热: 状态已随导入时同步恢复(见模块底部), 此处仅后台预载/重算。"""
    try:
        if _STATE_CACHE["data"] is None:
            _live_state()  # 磁盘无状态→后台全量重算(首访会等, 仅发生在数据变更后首次启动)
        else:
            _inputs()  # 状态已恢复→预载底层数据(池/个股接口首访不阻塞)
        value_pool()  # 预热股票池卡片, 首访不阻塞 ~10s 卡片计算
    except Exception as e:
        print(f"[value] prewarm failed: {type(e).__name__} {e}")


# 导入时同步恢复落盘状态/数据(秒级): uvicorn 绑端口前完成, 首访零等待; 失败则退回后台预热
def _restore_from_disk() -> None:
    try:
        hit = _load_persisted()
        if hit is not None:
            key, st = hit
            _STATE_CACHE.update(ts=time.time(), key=key, data=st)
        data = _load_inputs_disk()
        if data is not None:
            _CACHE.update(ts=time.time(), data=data)
            print("[value] state+inputs restored from disk")
    except Exception as e:
        print(f"[value] restore failed: {type(e).__name__} {e}")


if not _BACKGROUND_DISABLED:
    _restore_from_disk()


def _live_state(start: str = "2018-01-01", idle_yield: float = IDLE_YIELD_PCT) -> dict:
    """回测结果级缓存 + single-flight: 冷启动 ~25s 的重回测不会被并发请求重复执行,
    也不会堆满线程池拖死事件循环。"""
    key = (start, idle_yield)
    now = time.time()
    if _STATE_CACHE["data"] is not None and _STATE_CACHE["key"] == key and now - _STATE_CACHE["ts"] < _CACHE_TTL:
        return _STATE_CACHE["data"]
    with _COMPUTING["lock"]:
        if _COMPUTING["cond"] is None:
            _COMPUTING["cond"] = threading.Condition()
            first = True
        else:
            first = False
        cond = _COMPUTING["cond"]
    if first:
        try:
            st = _compute_state(start, idle_yield)
            _STATE_CACHE.update(ts=time.time(), key=key, data=st)
            _persist_state(key, st)
        finally:
            with cond:
                _COMPUTING["cond"] = None
                cond.notify_all()
    else:
        with cond:
            while _COMPUTING["cond"] is cond:
                cond.wait()
    if _STATE_CACHE["data"] is not None and _STATE_CACHE["key"] == key:
        return _STATE_CACHE["data"]
    return _compute_state(start, idle_yield)  # 计算失败或参数不同的兜底直算
