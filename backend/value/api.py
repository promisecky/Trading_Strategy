"""价值回归 API — /api/value/*。实盘视图=对缓存数据跑确定性回测取末日状态,
保证页面与回测口径一致。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query

from api.data import _prev_fire_time
from base.scheduler.job_manager import job_manager, run_job
from base.scheduler.job_registry import JOB_DEFS, JOB_FNS
from base.scheduler.scheduled_defs import VALUE_SCHEDULED_DEFS
from base.scheduler.tasks import scheduler
from value import store
from value.config import (
    DY_LOOKBACK_DAYS,
    IDLE_YIELD_PCT,
    MAX_SLOTS,
)
from value.engine import bias_series, z_series

router = APIRouter(prefix="/api/value", tags=["value"])

from value.state import (
    _ACTIVE_POOL_CACHE,
    _BACKGROUND_DISABLED,
    _CACHE_TTL,
    _POOL_CACHE,
    _inputs,
    _invalidate,
    _live_state,
    _prewarm,
)
from value.stock_api import router as stock_router

router.include_router(stock_router)


@router.get("/overview")
def value_overview(idle_yield: float = Query(IDLE_YIELD_PCT)):
    st = _live_state(idle_yield=idle_yield)
    if not st["ready"]:
        mp = st.get("migration_pending", 0)
        hint = (
            f"RAW+HFQ 双价迁移进行中({mp} 只待迁移), 完成后自动恢复 — 可在数据管理页查看「升级K线」任务进度"
            if mp
            else "无数据: 请在数据管理页运行「价值回归-拉取个股数据」"
        )
        return {"ready": False, "hint": hint, "migration_pending": mp}
    final = st["final"]
    # 持仓增强: 名称/现价(RAW)/盈亏%(HFQ 含分红)/仓位%(按末日净值, 真实金额口径)
    inp = _inputs()
    equity = st["history"][-1]["equity"] if st["history"] else 1.0
    positions = {}
    for code, p in final["positions"].items():
        kl = inp["kline"].get(code, {})
        row = kl.get(st["last_date"]) or (kl[max(kl)] if kl else None)
        price = row["close"] if row else None
        adj_now = row.get("aclose") if row else None
        pnl = round((adj_now / p["cost"] - 1) * 100, 2) if adj_now and p.get("cost") else None
        weight = round(p["raw_shares"] * price / equity * 100, 1) if price and equity else None
        positions[code] = {
            **p,
            "name": inp["snapshots"].get(code, {}).get("name"),
            "price": price,
            "cost": p.get("cost_raw") or p.get("cost"),  # 前端展示真实成交价
            "shares": p.get("raw_shares"),
            "pnl_pct": pnl,
            "weight_pct": weight,
        }
    return {
        "ready": True,
        "last_date": st["last_date"],
        "migration_pending": st.get("migration_pending", 0),
        "pool_size": len(final["pool"]),
        "pool": final["pool"],
        "positions": positions,
        "slots_used": len(final["positions"]),
        "max_slots": MAX_SLOTS,
        "cooldown": [
            {"code": c, "until_idx": u} for c, u in sorted(final["cooldown_until"].items(), key=lambda kv: -kv[1])
        ],
        "signals": st["signals"],
        "metrics": st["metrics"],
        "last_rebuild": st["pool_rebuilds"][-1] if st["pool_rebuilds"] else None,
    }


@router.get("/backtest")
def value_backtest(
    start: str = Query("2018-01-01"),
    end: str | None = Query(None, description="回测截止日(含), 缺省=全部数据"),
    idle_yield: float = Query(IDLE_YIELD_PCT),
):
    """指标基于全量回测(口径稳定), history/trades/重建记录按 [start, end] 窗口返回。"""
    st = _live_state(start=start, idle_yield=idle_yield)
    if not st["ready"]:
        raise HTTPException(status_code=404, detail="无可用数据, 先运行 value_fetch_data")
    history = st["history"]
    trades = st["trade_log"]
    rebuilds = st["pool_rebuilds"]
    if end:
        history = [h for h in history if h["date"] <= end]
        trades = [t for t in trades if t["exec_date"] <= end]
        rebuilds = [r for r in rebuilds if r["date"] <= end]
    return {
        "start": start,
        "end": end,
        "idle_yield_pct": idle_yield,
        "idle_fund": st.get("idle_fund"),
        "metrics": st["metrics"],
        "history": history,
        "trades": trades,
        "pool_rebuilds": rebuilds,
    }


def _carry_closes(kl: dict[str, dict], dates: list[str]) -> list[float | None]:
    """按全局交易日对齐的 HFQ 收盘序列(停牌前收盘填充, 上市前 None) — 指标/bias 专用口径。"""
    cs: list[float | None] = []
    last: float | None = None
    for d in dates:
        row = kl.get(d)
        if row is not None and row.get("aclose"):
            last = row["aclose"]
        cs.append(last)
    return cs


def _pool_cards(pool_rows: list[dict] | None = None) -> list[dict]:
    """股票池卡片(对标 ETF 流向分析卡): 价格/涨跌/PE/股息率/市值/ROE/恐慌指标。
    pool_rows 缺省=预览池(store.latest_pool, 每日门重判); 传入活跃池冻结名单时
    gates 为冻结日 as-of 快照(入池理由), 指标仍为最新日。"""
    inp = _inputs()
    dates = inp["dates"]
    if len(dates) < 2:
        return []
    last = dates[-1]
    cutoff = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=DY_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    pool = pool_rows if pool_rows is not None else store.latest_pool()[1]
    st = _live_state()
    holding = set((st.get("final") or {}).get("positions", {}).keys()) if st.get("ready") else set()
    active_pool = {p["code"] for p in ((st.get("final") or {}).get("pool", []) if st.get("ready") else [])}
    cards = []
    for p in pool:
        c = p["code"]
        kl = inp["kline"].get(c, {})
        snap = inp["snapshots"].get(c, {})
        # 个股自身最新两根K线(部分个股更新滞后于全局最新日时, 卡片仍展示自身最新值)
        # 价格展示用 RAW; 涨跌幅用 HFQ 比(除权日复权口径, 与行情软件一致)
        close = None
        a_cur = a_prev = None
        if kl:
            dmax = max(kl)
            close = kl[dmax]["close"]
            a_cur = kl[dmax].get("aclose")
            prior = [d for d in kl if d < dmax]
            if prior:
                a_prev = kl[max(prior)].get("aclose")
        chg = round((a_cur / a_prev - 1) * 100, 2) if a_cur and a_prev else None
        # 滚动一年股息率(已除权口径)
        dy = None
        if close:
            dy_sum = sum(
                d["dps"]
                for d in snap.get("dividends", [])
                if d.get("ex_date") and cutoff < d["ex_date"] <= last and (d.get("dps") or 0) > 0
            )
            dy = round(dy_sum / close * 100, 2)
        # 最新已披露年报 ROE(展示用, 不做前视约束)
        roes = [r for r in snap.get("roes", []) if r.get("roe") is not None]
        roe = roes[-1]["roe"] if roes else None
        shares = snap.get("total_shares_yi") or 0
        pe_map = inp["pe"].get(c, {})
        pe = pe_map.get(last)
        if pe is None:
            prior = [k for k in pe_map if k <= last]
            pe = pe_map[max(prior)] if prior else None
        cs = _carry_closes(kl, dates)
        bs = bias_series(cs)
        zs = z_series(bs)
        cards.append(
            {
                "code": c,
                "name": snap.get("name"),
                "industry": snap.get("industry"),
                "gates": p.get("gates", []),
                "price": close,
                "prev_close": None,
                "change_pct": chg,
                "pe_ttm": round(pe, 2) if pe is not None else None,
                "dy_pct": dy,
                "mcap_yi": round(close * shares, 1) if close and shares else None,
                "roe_pct": roe,
                "bias": round(bs[-1], 3) if bs and bs[-1] is not None else None,
                "z": round(zs[-1], 2) if zs and zs[-1] is not None else None,
                "holding": c in holding,
                "in_active_pool": c in active_pool,
            }
        )
    return cards


@router.get("/pool")
def value_pool():
    now = time.time()
    if _POOL_CACHE["data"] is not None and now - _POOL_CACHE["ts"] < _CACHE_TTL:
        return _POOL_CACHE["data"]
    rebuild_date, _pool = store.latest_pool()
    out = {
        "rebuild_date": rebuild_date,
        "cards": _pool_cards(),
        "hl_ready": not store.codes_missing_hl(),  # K线高低价升级是否完成(前端渲染模式提示)
    }
    _POOL_CACHE.update(ts=now, data=out)
    return out


@router.get("/active_pool")
def value_active_pool():
    """活跃池(季度首日冻结)卡片: 与预览池同构, 但成员=回测末日生效池,
    gates 为冻结日 as-of 快照(入池理由), 指标为最新日 — 前端"活跃池"视图数据源。"""
    now = time.time()
    if _ACTIVE_POOL_CACHE["data"] is not None and now - _ACTIVE_POOL_CACHE["ts"] < _CACHE_TTL:
        return _ACTIVE_POOL_CACHE["data"]
    st = _live_state()
    if not st.get("ready"):
        raise HTTPException(status_code=404, detail="无可用回测状态, 先运行 value_fetch_data")
    final_pool = (st.get("final") or {}).get("pool", [])
    rb = st["pool_rebuilds"][-1] if st["pool_rebuilds"] else None
    out = {
        "rebuild_date": rb["date"] if rb else None,
        "cards": _pool_cards(final_pool),
        "hl_ready": not store.codes_missing_hl(),
    }
    _ACTIVE_POOL_CACHE.update(ts=now, data=out)
    return out


@router.get("/scheduled")
def value_scheduled():
    """价值回归专属定时任务全景(仅本页展示, 不并入 ETF 定时任务页)。"""
    now = datetime.now().astimezone()
    jobs = {j.id: j for j in scheduler.get_jobs()}
    out = []
    for tid, defn in VALUE_SCHEDULED_DEFS.items():
        j = jobs.get(tid)
        nr = j.next_run_time if j else None
        pr = None
        if nr:
            interval = getattr(j.trigger, "interval", None)
            pr = nr - interval if interval is not None else _prev_fire_time(j.trigger, now)
        out.append(
            {
                "id": tid,
                **defn,
                "next_run": nr.isoformat() if nr else None,
                "prev_run": pr.isoformat() if pr else None,
            }
        )
    return out


@router.post("/refresh")
def value_refresh():
    """触发个股数据抓取任务(后台异步, 断点续传)。"""
    task = "value_fetch_data"
    if not job_manager.can_start(task, JOB_DEFS[task]["exclusive"]):
        raise HTTPException(status_code=409, detail="任务正在运行,请稍后再试")
    import asyncio
    from functools import partial

    job_id = job_manager.submit(task, {}, JOB_DEFS[task]["exclusive"])
    asyncio.create_task(run_job(job_id, partial(JOB_FNS[task])))
    _invalidate()
    return {"job_id": job_id}


# 预热线程必须在所有函数定义之后启动(其内部引用 value_pool 等后定义符号)
if not _BACKGROUND_DISABLED:
    threading.Thread(target=_prewarm, args=(value_pool,), daemon=True).start()
