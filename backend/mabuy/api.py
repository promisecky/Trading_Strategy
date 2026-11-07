"""破线买入策略 API — /api/mabuy/*。

页面视图 = 对库内规范序列跑确定性回测(与实验期同一套引擎约定), 保证"图上买卖点"
与"指标数字"同源同口径。所有计算只读 mabuy_* 表, 不触碰其它策略的数据与代码。
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from mabuy import engine, store
from mabuy.config import (
    CASH_RATE,
    COST,
    DEFAULT_EXIT,
    DEFAULT_MA,
    DEFAULT_TARGET_PCT,
    EXIT_RULES,
    FINDINGS,
    HARD_STOP_CHOICES,
    INSTRUMENTS,
    MA_WINDOWS,
    RULES_VERSION,
    SIGNAL_BASIS,
    TARGET_CHOICES,
    TIME_CHOICES,
    TRAIL_CHOICES,
)

router = APIRouter(prefix="/api/mabuy", tags=["mabuy"])

_CACHE: dict = {"fp": None, "ts": 0.0, "data": None}
_OV_CACHE: dict = {"fp": None, "ts": 0.0, "data": None}
_CACHE_TTL = 900  # 数据仅随刷新任务变化, 指纹含各标的末日与行数
_REFRESH: dict = {"running": False, "started_at": None, "finished_at": None, "result": None, "error": None}
_LOCK = threading.Lock()


def _fingerprint() -> str:
    st = store.codes_with_rows()
    return json.dumps({c: (v["rows"], v["last"]) for c, v in sorted(st.items())}, sort_keys=True)


def _bars(code: str) -> list[dict]:
    bars = store.get_bars(code)
    if not bars:
        raise HTTPException(404, f"{code} 无数据: 请先调用 POST /api/mabuy/refresh 拉取(或首次 seed)")
    return bars


def _params(
    ma: int, exit_rule: str, target: float, stop: float | None, trail: float | None,
    hold: int | None, exit_ma: int, cost: float, signal: str, buffer_pct: float,
    entry_timing: str, exit_timing: str, start: str | None, end: str | None,
) -> engine.Params:
    return engine.Params(
        ma=ma, exit_rule=exit_rule, target_pct=target, hard_stop_pct=stop, trail_pct=trail,
        max_hold=hold, exit_ma=exit_ma or ma, cost=cost, cash_rate=CASH_RATE, signal=signal,
        entry_buffer_pct=buffer_pct, entry_timing=entry_timing, exit_timing=exit_timing,
        start=start or None, end=end or None,
    )


@router.get("/overview")
def overview() -> dict:
    """标的清单 + 数据状态 + 参数选项 + 验证结论(诚实披露, 随页面展示)。"""
    fp = _fingerprint()
    now = time.time()
    ov_key = f"overview|{fp}"
    if _OV_CACHE["fp"] == ov_key and now - _OV_CACHE["ts"] < _CACHE_TTL:
        return _OV_CACHE["data"]
    items = []
    for inst in INSTRUMENTS:
        code = inst["code"]
        s = store.summary(code)
        info = {
            "code": code, "name": inst["name"], "kind": inst["kind"], "source": inst["source"],
            "note": inst["note"], "rows": s["rows"] if s else 0,
            "first": s["first"] if s else None, "last": s["last"] if s else None,
            "updated": s["updated"] if s else None,
            "signal_days": max((s["rows"] if s else 0) - max(MA_WINDOWS) - 1, 0),
            "ready": bool(s and s["rows"] >= min(MA_WINDOWS) + 5),
            "ma250_from": s["ma250_from"] if s else None,
            "dividends": s["dividends"] if s else 0,
            "dps_total": s["dps_total"] if s else 0,
        }
        if s and s["rows"] >= 2 and s["first_close"]:
            yrs = max(s["rows"] / 243, 1e-9)
            tr = s["last_close"] / s["first_close"] - 1
            raw = (s["last_raw"] / s["first_raw"] - 1) if s["first_raw"] else 0.0
            info.update({
                "years": round(yrs, 1),
                "tr_total_ret": round(tr, 6),
                "tr_cagr": round((1 + tr) ** (1 / yrs) - 1, 6),
                "price_total_ret": round(raw, 6),
                "dividend_contrib_pp": round((tr - raw) * 100, 2),
            })
        items.append(info)
    try:
        last_refresh = json.loads(store.get_meta("last_refresh") or "null")
    except json.JSONDecodeError:
        last_refresh = None
    out = {
        "ready": any(i["ready"] for i in items),
        "rules_version": RULES_VERSION,
        "instruments": items,
        "options": {
            "ma_windows": list(MA_WINDOWS), "default_ma": DEFAULT_MA,
            "exit_rules": [{"key": k, "label": v} for k, v in EXIT_RULES.items()],
            "default_exit": DEFAULT_EXIT,
            "targets": list(TARGET_CHOICES), "default_target": DEFAULT_TARGET_PCT,
            "hard_stops": list(HARD_STOP_CHOICES), "trails": list(TRAIL_CHOICES),
            "holds": list(TIME_CHOICES), "signal_basis": list(SIGNAL_BASIS),
            "default_cost": COST,
        },
        "findings": FINDINGS,
        "refresh": {**_REFRESH},
        "last_refresh": last_refresh,
        "seeded_at": store.get_meta("seeded_at"),
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _LOCK:
        _OV_CACHE.update(fp=ov_key, ts=now, data=out)
    return out


@router.get("/backtest")
def backtest(
    code: str = Query(..., description="标的代码"),
    ma: int = Query(DEFAULT_MA, ge=5, le=1000),
    exit_rule: str = Query(DEFAULT_EXIT),
    target: float = Query(DEFAULT_TARGET_PCT, gt=0, le=500),
    stop: float | None = Query(None, gt=0, le=90),
    trail: float | None = Query(None, gt=0, le=90),
    hold: int | None = Query(None, gt=0, le=5000),
    exit_ma: int | None = Query(None, ge=5, le=1000),
    cost: float = Query(COST, ge=0, le=0.02),
    signal: str = Query("tr"),
    buffer_pct: float = Query(0.0, ge=0, le=30),
    entry_timing: str = Query("next_open"),
    exit_timing: str = Query("next_open"),
    start: str | None = Query(None),
    end: str | None = Query(None),
) -> dict:
    """单次回测: K线 + 均线 + 买卖点 + 净值/回撤曲线 + 指标 + 逐笔归因。"""
    fp = _fingerprint()
    key = json.dumps([fp, code, ma, exit_rule, target, stop, trail, hold, exit_ma, cost,
                      signal, buffer_pct, entry_timing, exit_timing, start, end], sort_keys=True)
    now = time.time()
    if _CACHE["fp"] == key and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["data"]
    bars = _bars(code)
    p = _params(ma, exit_rule, target, stop, trail, hold, exit_ma, cost, signal, buffer_pct,
                entry_timing, exit_timing, start, end)
    try:
        res = engine.run_backtest(bars, p)
        out = engine.build_response(res)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    out["code"] = code
    out["name"] = next((i["name"] for i in INSTRUMENTS if i["code"] == code), code)
    out["kind"] = next((i["kind"] for i in INSTRUMENTS if i["code"] == code), "")
    out["note"] = next((i["note"] for i in INSTRUMENTS if i["code"] == code), "")
    out["dividends"] = store.get_dividends(code)
    out["rules_version"] = RULES_VERSION
    if out.get("ready"):
        with _LOCK:
            _CACHE.update(fp=key, ts=now, data=out)
    return out


@router.get("/matrix")
def matrix(
    codes: str = Query("510720,H00151,510880,H00015,H00922,H00300", description="逗号分隔标的"),
    mas: str = Query("125,250"),
    targets: str = Query("5,10,15"),
    stop: float | None = Query(None, gt=0, le=90),
    cost: float = Query(COST, ge=0, le=0.02),
    start: str | None = Query(None),
    end: str | None = Query(None),
) -> dict:
    """多标的 × 多均线 × 多止盈档的回撤/收益对比矩阵(回答"回撤如何"的主表)。"""
    code_list = [c.strip() for c in codes.split(",") if c.strip()]
    ma_list = sorted({int(x) for x in mas.split(",") if x.strip()})
    tg_list = sorted({float(x) for x in targets.split(",") if x.strip()})
    if len(code_list) > 20 or len(ma_list) > 6 or len(tg_list) > 10:
        raise HTTPException(400, "矩阵规模过大(标的≤20, 均线≤6, 止盈档≤10)")
    bars_by_code = {}
    for c in code_list:
        try:
            bars_by_code[c] = store.get_bars(c)
        except Exception:  # noqa: BLE001
            bars_by_code[c] = []
    base = engine.Params(hard_stop_pct=stop, cost=cost, start=start or None, end=end or None)
    rows = engine.matrix(bars_by_code, code_list, ma_list, tg_list, base)
    names = {i["code"]: i["name"] for i in INSTRUMENTS}
    return {
        "rows": rows,
        "codes": code_list,
        "names": {c: names.get(c, c) for c in code_list},
        "mas": ma_list,
        "targets": tg_list,
        "stop": stop,
        "rules_version": RULES_VERSION,
    }


@router.post("/refresh")
def refresh(mode: str = Query("incremental", description="seed=用已验证缓存建库 / full=从源全量重拉")) -> dict:
    """数据刷新(后台线程, 单飞)。full 会打外部源(腾讯限流+中证官网), 约 1~3 分钟。"""
    with _LOCK:
        if _REFRESH["running"]:
            return {"started": False, "reason": "已有刷新任务在跑", "refresh": _REFRESH}
        _REFRESH.update(running=True, started_at=datetime.now().strftime("%H:%M:%S"),
                        finished_at=None, result=None, error=None)

    def _job() -> None:
        try:
            from mabuy import fetch

            if mode == "seed":
                r = fetch.seed_from_cache()
            else:
                r = fetch.refresh_all()
            with _LOCK:
                _REFRESH.update(running=False, finished_at=datetime.now().strftime("%H:%M:%S"), result=r)
            with _LOCK:
                _CACHE.update(fp=None, ts=0.0, data=None)  # 数据变了, 失效回测缓存
                _OV_CACHE.update(fp=None, ts=0.0, data=None)
        except Exception as e:  # noqa: BLE001
            with _LOCK:
                _REFRESH.update(running=False, finished_at=datetime.now().strftime("%H:%M:%S"),
                                error=f"{type(e).__name__}: {e}")

    threading.Thread(target=_job, daemon=True, name="mabuy-refresh").start()
    return {"started": True, "mode": mode}


@router.get("/refresh/status")
def refresh_status() -> dict:
    return {"refresh": _REFRESH, "rows": store.codes_with_rows()}
