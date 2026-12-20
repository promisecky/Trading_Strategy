"""寻底策略 API — /api/bottom/*。实盘视图=对库内双指数跑确定性回测取末日状态。"""

from __future__ import annotations

import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from api.data import _prev_fire_time
from base.scheduler.scheduled_defs import BOTTOM_SCHEDULED_DEFS
from base.scheduler.tasks import scheduler
from bottom import engine, store
from bottom.config import (
    ADD_STEP_PCT,
    ALLOC_PER_ENTRY,
    BASE_DATE,
    BOND_CODE,
    BOND_NAME,
    BOND_SOURCE,
    CONFIRM_DAYS,
    ENTRY_LAG_DAYS,
    EQ_CODE,
    EQ_NAME,
    EQ_SOURCE,
    GAP_DAYS,
    RULES_VERSION,
)

router = APIRouter(prefix="/api/bottom", tags=["bottom"])

_CACHE: dict = {"fp": None, "ts": 0.0, "data": None}
_CACHE_TTL = 3600  # 数据仅随抓取任务变化, 指纹=双指数末日


def _compute() -> dict:
    dates, eq_raw, bond_raw = store.get_series()
    if len(dates) < 500:
        raise HTTPException(503, "寻底数据不足: 请先在数据管理触发 bottom_update 种子拉取")
    ds, eq, bond = engine.build_norm(dates, eq_raw, bond_raw, BASE_DATE)
    below = engine.below_series(eq, bond)
    above_run = engine.above_run_series(below)
    episodes = engine.detect_episodes(below)
    tranches = engine.step_tranches(episodes, eq, below, ADD_STEP_PCT)  # v2 加仓点
    recross = [t for _, _, tr in episodes for t in tr]  # v1 加仓点(对照)
    ep_starts = [tr[0] for _, _, tr in episodes]
    last = ds[-1]
    win10 = f"{int(last[:4]) - 10}{last[4:]}"

    # 当前状态: 是否处于底部区 / 区首 / 区龄 / 今日是否加仓信号
    in_zone = bool(below[-1])
    zone_start = None
    zone_days = 0
    if in_zone:
        for st, en, _tr in episodes:
            if st <= len(ds) - 1 <= en:
                zone_start = ds[st]
                zone_days = len(ds) - 1 - st + 1
    tranche_today = (len(ds) - 1) in tranches

    def bt(entries, rule, idle, start):
        m, trades, _ = engine.run_portfolio(
            ds,
            eq,
            bond,
            below,
            entries,
            rule,
            lag=ENTRY_LAG_DAYS,
            start=start,
            above_run=above_run,
            idle=idle,
        )
        return {"metrics": m, "trades": trades}

    head_win10 = bt(tranches, "EXIT_EPISODE", "bond", win10)
    head_full = bt(tranches, "EXIT_EPISODE", "bond", ds[0])
    zone_win10 = bt(ep_starts, "EXIT_EPISODE", "cash", win10)
    tranche_cash_win10 = bt(tranches, "EXIT_EPISODE", "cash", win10)
    hold250_win10 = bt(tranches, "HOLD250", "cash", win10)
    recross_win10 = bt(recross, "EXIT_EPISODE", "bond", win10)

    ep_rows = []
    for st, en, tr in episodes:
        s = engine.episode_fwd_stats(eq, bond, below, st)
        ep_rows.append(
            {
                "start": ds[st],
                "end": ds[en],
                "days": en - st + 1,
                "n_tranche": len(tr),
                "ratio": round(eq[st] / bond[st], 3),
                "f250": s["f250"],
                "f500": s["f500"],
                "mdd250": s["mdd250"],
            }
        )

    return {
        "ds": ds,
        "eq": eq,
        "bond": bond,
        "below": below,
        "episodes": episodes,
        "tranches": tranches,
        "ep_rows": ep_rows,
        "win10": win10,
        "overview": {
            "last_date": last,
            "base_date": BASE_DATE,
            "rules_version": RULES_VERSION,
            "params": {
                "confirm_days": CONFIRM_DAYS,
                "gap_days": GAP_DAYS,
                "entry_lag_days": ENTRY_LAG_DAYS,
                "alloc_per_entry": round(ALLOC_PER_ENTRY, 4),
                "add_step_pct": ADD_STEP_PCT,
            },
            "sources": {
                "eq": {"code": EQ_CODE, "name": EQ_NAME, "source": EQ_SOURCE},
                "bond": {"code": BOND_CODE, "name": BOND_NAME, "source": BOND_SOURCE},
            },
            "state": {
                "ratio": round(eq[-1] / bond[-1], 4),
                "in_zone": in_zone,
                "zone_start": zone_start,
                "zone_days": zone_days,
                "tranche_today": tranche_today,
                "episodes_count": len(episodes),
                "tranches_count": len(tranches),
            },
            "metrics": {
                "headline_win10": head_win10["metrics"],
                "headline_full": head_full["metrics"],
                "zone_only_win10": zone_win10["metrics"],
                "tranche_cash_win10": tranche_cash_win10["metrics"],
                "hold250_win10": hold250_win10["metrics"],
                "recross_v1_win10": recross_win10["metrics"],
                "baseline_eq_win10": engine.bh_metrics(ds, eq, win10),
                "baseline_bond_win10": engine.bh_metrics(ds, bond, win10),
                "baseline_eq_full": engine.bh_metrics(ds, eq, ds[0]),
            },
            "updated_at": store.get_meta("last_update"),
        },
        "backtests": {
            "win10": {
                "tranche_exit_bond": head_win10,
                "tranche_recross_v1_exit_bond": recross_win10,
                "tranche_exit_cash": tranche_cash_win10,
                "zone_exit_cash": zone_win10,
                "tranche_hold250_cash": hold250_win10,
            },
            "full": {"tranche_exit_bond": head_full},
        },
    }


def _cached() -> dict:
    fp = (store.last_date("eq_close"), store.last_date("bond_close"))
    now = time.time()
    if _CACHE["data"] is not None and _CACHE["fp"] == fp and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["data"]
    data = _compute()
    _CACHE.update(fp=fp, ts=now, data=data)
    return data


@router.get("/overview")
def overview():
    return _cached()["overview"]


@router.get("/series")
def series():
    """归一化双线 + 跌破状态(图表用)。"""
    c = _cached()
    return {
        "base_date": BASE_DATE,
        "points": [
            {"d": d, "e": round(e, 4), "b": round(b, 4), "z": 1 if z else 0}
            for d, e, b, z in zip(c["ds"], c["eq"], c["bond"], c["below"])
        ],
        "episodes": c["ep_rows"],
    }


@router.get("/episodes")
def episodes():
    return {"episodes": _cached()["ep_rows"]}


@router.get("/backtest")
def backtest(window: str = Query("10y", pattern="^(10y|full)$")):
    c = _cached()
    key = "win10" if window == "10y" else "full"
    out = {"window": window, "start": c["win10"] if window == "10y" else c["ds"][0], "rules": {}}
    for name, res in c["backtests"][key].items():
        out["rules"][name] = res
    # 主规则权益曲线(周采样, 控体积)
    _m, _trades, curve = engine.run_portfolio(
        c["ds"],
        c["eq"],
        c["bond"],
        c["below"],
        c["tranches"],
        "EXIT_EPISODE",
        lag=ENTRY_LAG_DAYS,
        start=out["start"],
        above_run=engine.above_run_series(c["below"]),
        idle="bond",
    )
    step = max(1, len(curve) // 500)
    out["curve"] = [{"d": d, "v": round(v, 4)} for d, v in curve[::step]] + (
        [{"d": curve[-1][0], "v": round(curve[-1][1], 4)}] if len(curve) % step else []
    )
    out["baselines"] = {
        "eq": engine.bh_metrics(c["ds"], c["eq"], out["start"]),
        "bond": engine.bh_metrics(c["ds"], c["bond"], out["start"]),
    }
    return out


@router.get("/scheduled")
def bottom_scheduled():
    """寻底策略专属定时任务全景(仅本页展示)。"""
    now = datetime.now().astimezone()
    jobs = {j.id: j for j in scheduler.get_jobs()}
    out = []
    for tid, defn in BOTTOM_SCHEDULED_DEFS.items():
        j = jobs.get(tid)
        nr = j.next_run_time if j else None
        pr = None
        if nr:
            interval = getattr(j.trigger, "interval", None)
            pr = nr - interval if interval is not None else _prev_fire_time(j.trigger, now)
        out.append(
            {"id": tid, **defn, "next_run": nr.isoformat() if nr else None, "prev_run": pr.isoformat() if pr else None}
        )
    return out


@router.get("/refresh")
def refresh():
    """手动同步刷新(秒级: 增量双指数); 数据管理页任务触发走 job bottom_update。"""
    from bottom.fetch import task_bottom_daily_update

    res = task_bottom_daily_update()
    _CACHE.update(fp=None, data=None)
    return res
