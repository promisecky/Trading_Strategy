"""四标的策略 API — /api/quad/*。

页面视图 = 对库内规范序列跑确定性回测, 保证"图上买卖点"与"指标数字"同源同口径。
所有计算只读 quad_* 表, 不触碰其它策略模块的数据与代码。
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from api.data import _prev_fire_time
from base.scheduler.scheduled_defs import QUAD_SCHEDULED_DEFS
from base.scheduler.tasks import scheduler
from quad import store
from quad.config import BY_CODE, COST, FINDINGS, INSTRUMENTS, RULES_VERSION
from quad.control import pb_forward_rank, run_controls
from quad.engine import build_indicators, run_backtest
from quad.pb import pb_for_instrument, pb_status
from quad.report import current_state, curve_metrics, trade_rows, trade_stats

router = APIRouter(prefix="/api/quad", tags=["quad"])

_CACHE: dict = {"fp": None, "ts": 0.0, "data": None}
_OV_CACHE: dict = {"fp": None, "ts": 0.0, "data": None}
_ACT_CACHE: dict = {"fp": None, "ts": 0.0, "data": None}
_CACHE_TTL = 900
_REFRESH: dict = {"running": False, "started_at": None, "finished_at": None, "result": None, "error": None}
_LOCK = threading.Lock()


def _fingerprint() -> str:
    st = store.codes_with_rows()
    pb = {code: len(store.get_valuation(code)) for code in ("000300", "000905")}
    return json.dumps({"k": {c: (v["rows"], v["last"]) for c, v in sorted(st.items())}, "pb": pb}, sort_keys=True)


def _bars(code: str) -> list[dict]:
    inst = BY_CODE.get(code)
    if not inst:
        raise HTTPException(404, f"未知标的: {code}")
    bars = store.get_bars(code)
    if not bars:
        raise HTTPException(404, f"{code} 无数据: 请先 POST /api/quad/refresh?full=true 拉取")
    return bars


def _series(bars: list[dict], ind, res, first_i: int) -> dict:
    k = 1.0 / (bars[-1].get("factor") or 1.0)
    dates = res.dates
    eq, bh = res.equity, []
    closes = [b["close"] for b in bars]
    base = closes[first_i] if first_i < len(closes) else 1.0
    bh = [1.0 if i < first_i else closes[i] / base for i in range(len(bars))]
    dd, dd_bh = [], []
    peak = peak_bh = 1.0
    for i in range(len(bars)):
        peak = max(peak, eq[i])
        peak_bh = max(peak_bh, bh[i])
        dd.append(round((eq[i] / peak - 1) * 100, 3))
        dd_bh.append(round((bh[i] / peak_bh - 1) * 100, 3))

    def cut(vals: list, nd: int = 4) -> list:
        return [None if v is None else round(v, nd) for v in vals[first_i:]]

    def padded(vals: list, nd: int = 4) -> list:
        """估值型标的的慢线/斜率为空序列 → 补 None 保证与 dates 等长。"""
        return cut(list(vals) + [None] * (len(bars) - len(vals)), nd)

    return {
        "dates": dates[first_i:],
        "open": cut([b["open"] * k for b in bars]),
        "high": cut([b["high"] * k for b in bars]),
        "low": cut([b["low"] * k for b in bars]),
        "close": cut([b["close"] * k for b in bars]),
        "raw_close": [b["raw_close"] for b in bars[first_i:]],
        "ma_fast": cut([None if v is None else v * k for v in ind.ma_fast]),
        "ma_slow": padded([None if v is None else v * k for v in ind.ma_slow]),
        "slope": padded(ind.slope, 6),
        "pb": [None if not s else s["pb"] for s in ind.pb][first_i:],
        "pb_pct": [None if not s else round(s["pct"], 4) for s in ind.pb][first_i:],
        "pb_asof": [None if not s else s["asof"] for s in ind.pb][first_i:],
        "equity": [round(v, 6) for v in eq[first_i:]],
        "bh": [round(v, 6) for v in bh[first_i:]],
        "drawdown": dd[first_i:],
        "bh_drawdown": dd_bh[first_i:],
        "in_pos": res.in_pos[first_i:],
        "below_run": ind.below_run[first_i:],
        "armed_count": res.armed_count[first_i:],
        "atr": padded([None if v is None else v * k for v in ind.atr]),
        "vol60": padded(ind.vol, 4),
    }


def _next_trading_day(after: str) -> str | None:
    """下一个交易日(共享交易日历含未来休市安排); 日历不可用时返回 None, 页面退回"次一交易日"。"""
    try:
        from base.store.calendar_repo import get_trade_days

        days = get_trade_days(after, None)
    except Exception:
        return None
    return next((d for d in days if d > after), None)


def _compute(code: str, with_control: bool = True) -> dict:
    inst = BY_CODE[code]
    bars = _bars(code)
    pbs = pb_for_instrument(inst)
    ind = build_indicators(bars, inst, pbs)
    if ind.first_i >= len(bars) - 2:
        return {"ready": False, "code": code, "hint": "数据不足: 均线/估值暖机未完成, 请先刷新数据"}
    res = run_backtest(bars, inst, ind, COST)
    first_i = ind.first_i
    metrics = curve_metrics(res.equity[first_i:], res.dates[first_i:])
    bh_curve = [b["close"] for b in bars]
    bh = [bh_curve[i] / bh_curve[first_i] for i in range(first_i, len(bars))]
    bench = curve_metrics(bh, res.dates[first_i:])
    yrs = metrics.get("years", 0.0)
    metrics.update(trade_stats(res.trades, yrs))
    metrics["exposure"] = sum(1 for x in res.in_pos[first_i:] if x) / max(len(res.in_pos) - first_i, 1)
    metrics["excess_cagr"] = metrics.get("cagr", 0.0) - bench.get("cagr", 0.0)
    metrics["excess_total"] = metrics.get("total_ret", 0.0) - bench.get("total_ret", 0.0)
    ctrl = run_controls(bars, inst, ind, res.trades, metrics.get("cagr", 0.0)) if with_control else {}
    audit_raw = store.get_audit(code).get("payload")
    audit = json.loads(audit_raw) if audit_raw else {}
    out = {
        "ready": True,
        "code": code,
        "name": inst["name"],
        "kind": inst["kind"],
        "thesis": inst["thesis"],
        "rule_text": inst["rule_text"],
        "note": inst["note"],
        "weight_hint": inst["weight_hint"],
        "index_name": inst["index_name"],
        "rules_version": RULES_VERSION,
        "cost": COST,
        "params": {
            k: inst[k]
            for k in (
                "buy_pct",
                "sell_pct",
                "ma",
                "break_confirm",
                "fast_ma",
                "slow_ma",
                "confirm_days",
                "gate",
                "take_profit",
                "trail_arm",
                "trail_draw",
                "atr_window",
                "atr_mult",
                "weight_mode",
                "vol_target",
                "vol_window",
            )
            if k in inst
        },
        "series": _series(bars, ind, res, first_i),
        "metrics": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in metrics.items()},
        "benchmark": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in bench.items()},
        "trades": trade_rows(res.trades, bars, first_i),
        "events": store.get_events(code),
        "state": current_state(bars, inst, ind, res, _next_trading_day(bars[-1]["date"])),
        "control": ctrl,
        "audit": audit,
        "findings": FINDINGS,
    }
    if inst["kind"] == "valuation" and pbs:
        out["pb_rank"] = pb_forward_rank(pbs)
    return out


@router.get("/overview")
def overview() -> dict:
    """标的清单 + 数据状态 + PB 覆盖 + 规则 + 结论披露 + 刷新状态。"""
    fp = _fingerprint()
    now = time.time()
    key = f"overview|{fp}"
    if _OV_CACHE["fp"] == key and now - _OV_CACHE["ts"] < _CACHE_TTL:
        return _OV_CACHE["data"]
    items = []
    for inst in INSTRUMENTS:
        s = store.summary(inst["code"])
        item = {
            "code": inst["code"],
            "name": inst["name"],
            "kind": inst["kind"],
            "thesis": inst["thesis"],
            "rule_text": inst["rule_text"],
            "note": inst["note"],
            "weight_hint": inst["weight_hint"],
            "index_name": inst["index_name"],
            "rows": s["rows"] if s else 0,
            "first": s["first"] if s else None,
            "last": s["last"] if s else None,
            "events": s["events"] if s else 0,
            "ready": bool(s and s["rows"] > 260),
        }
        if s and s["first_close"]:
            yrs = max(s["rows"] / 243, 1e-9)
            item["years"] = round(yrs, 1)
            item["tr_total_ret"] = round(s["last_close"] / s["first_close"] - 1, 6)
            item["price_total_ret"] = round(s["last_raw"] / s["first_raw"] - 1, 6) if s["first_raw"] else None
            item["dividend_contrib_pp"] = round((item["tr_total_ret"] - item["price_total_ret"]) * 100, 2)
        items.append(item)
    try:
        last_refresh = json.loads(store.get_meta("last_refresh") or "null")
    except json.JSONDecodeError:
        last_refresh = None
    out = {
        "ready": any(i["ready"] for i in items),
        "instruments": items,
        "pb": pb_status(),
        "findings": FINDINGS,
        "rules_version": RULES_VERSION,
        "refresh": {**_REFRESH},
        "last_refresh": last_refresh,
        "schedule": {k: v["schedule"] for k, v in QUAD_SCHEDULED_DEFS.items()},
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _LOCK:
        _OV_CACHE.update(fp=key, ts=now, data=out)
    return out


@router.get("/backtest")
def backtest(code: str = Query(..., description="510300 / 510500 / 159949 / 588000")) -> dict:
    """单标的完整回测: K线+均线+PB分位 + 买卖点 + 净值/回撤 + 指标 + 逐笔 + 随机对照 + 体检。"""
    fp = _fingerprint()
    key = json.dumps([fp, code], sort_keys=True)
    now = time.time()
    if _CACHE["fp"] == key and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["data"]
    out = _compute(code)
    if out.get("ready"):
        with _LOCK:
            _CACHE.update(fp=key, ts=now, data=out)
    return out


@router.get("/actions")
def actions() -> dict:
    """四标的"下一交易日操作指引"汇总(轻量口径: 不跑随机对照), 给首屏操作条用。"""
    fp = _fingerprint()
    now = time.time()
    key = f"actions|{fp}"
    if _ACT_CACHE["fp"] == key and now - _ACT_CACHE["ts"] < _CACHE_TTL:
        return _ACT_CACHE["data"]
    items = []
    for inst in INSTRUMENTS:
        try:
            d = _compute(inst["code"], with_control=False)
        except HTTPException as e:
            items.append({"code": inst["code"], "name": inst["name"], "ready": False, "error": str(e.detail)})
            continue
        s = d.get("state") or {}
        g = s.get("guidance") or {}
        items.append(
            {
                "code": inst["code"],
                "name": inst["name"],
                "kind": inst["kind"],
                "ready": bool(d.get("ready")),
                "as_of": s.get("as_of"),
                "action": g.get("action", "WAIT"),
                "title": g.get("title", ""),
                "lines": g.get("lines", []),
                "weight": g.get("weight"),
                "in_pos": s.get("in_pos", False),
                "pnl": s.get("pnl"),
                "next_trading_day": s.get("next_trading_day"),
                "last_executed": s.get("last_executed"),
                "pending_reason": s.get("pending_reason", ""),
            }
        )
    out = {
        "items": items,
        "need_action": sum(1 for i in items if i["action"] in ("BUY", "SELL")),
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rules_version": RULES_VERSION,
    }
    with _LOCK:
        _ACT_CACHE.update(fp=key, ts=now, data=out)
    return out


@router.get("/scheduled")
def scheduled() -> list[dict]:
    """本页专属定时任务(只在本页展示, 不并入 ETF 定时任务页)。"""
    now = datetime.now().astimezone()
    jobs = {j.id: j for j in scheduler.get_jobs()}
    out = []
    for tid, defn in QUAD_SCHEDULED_DEFS.items():
        j = jobs.get(tid)
        nr = j.next_run_time if j else None
        pr = None
        if j is not None and nr:
            interval = getattr(j.trigger, "interval", None)
            pr = nr - interval if interval is not None else _prev_fire_time(j.trigger, now)
        out.append(
            {"id": tid, **defn, "next_run": nr.isoformat() if nr else None, "prev_run": pr.isoformat() if pr else None}
        )
    return out


@router.post("/refresh")
def refresh(full: bool = Query(False, description="true=全量重拉(含价格体检), false=增量")) -> dict:
    """后台线程单飞刷新; full 会打外部源(腾讯+东财+中证+乐咕), 约 1~3 分钟。"""
    with _LOCK:
        if _REFRESH["running"]:
            return {"started": False, "reason": "已有刷新任务在跑", "refresh": _REFRESH}
        _REFRESH.update(
            running=True, started_at=datetime.now().strftime("%H:%M:%S"), finished_at=None, result=None, error=None
        )

    def _job() -> None:
        from quad.fetch import refresh_all

        try:
            res = refresh_all(full=full)
            with _LOCK:
                _REFRESH.update(running=False, finished_at=datetime.now().strftime("%H:%M:%S"), result=res)
                _CACHE.update(fp=None, ts=0.0, data=None)
                _OV_CACHE.update(fp=None, ts=0.0, data=None)
                _ACT_CACHE.update(fp=None, ts=0.0, data=None)
        except Exception as e:
            with _LOCK:
                _REFRESH.update(
                    running=False, finished_at=datetime.now().strftime("%H:%M:%S"), error=f"{type(e).__name__}: {e}"
                )

    threading.Thread(target=_job, daemon=True, name="quad-refresh").start()
    return {"started": True, "full": full}


@router.get("/refresh/status")
def refresh_status() -> dict:
    return {"refresh": _REFRESH, "rows": store.codes_with_rows(), "pb": pb_status()}
