"""日K网格工作台 API — /api/grid/*。

接口分工:
  GET  /instrument  按需抓取并缓存某代码的不复权日K, 返回元信息(名称/来源/截止日);
  GET  /kline       日K序列(看图和拖选定价区间用);
  POST /plan        定价 + 整手仓位 + 稳健筛选 + 回放, 一次性返回确定性结果。

全部计算只读 grid_* 表与本地交易日历, 不触碰其它策略模块的数据与代码。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from base.store.calendar_repo import get_trade_days
from grid import config, engine, sources, store

router = APIRouter(prefix="/api/grid", tags=["grid"])


class PlanIn(BaseModel):
    code: str
    sel_start: str
    sel_end: str
    replay_start: str
    capital: float = Field(default=config.CAPITAL, gt=0)
    commission_bp: float | None = None
    min_commission: float | None = None
    slippage_bp: float | None = None
    stamp_tax_bp: float | None = None
    stop_mode: str = config.STOP_MODE_DEFAULT  # none / line / capital
    stop_pct: float | None = None
    keep_lots: int = 0  # 卖到剩余档数下限(0=可卖完, 1=保留一格底仓)


class SavedIn(BaseModel):
    title: str | None = None
    code: str
    name: str | None = None
    sel_start: str
    sel_end: str
    replay_start: str
    capital: float = config.CAPITAL
    commission_bp: float = config.COMMISSION_BP
    min_commission: float = config.MIN_COMMISSION
    slippage_bp: float = config.SLIPPAGE_BP
    stamp_tax_bp: float = config.STAMP_TAX_STOCK_BP
    stop_mode: str = config.STOP_MODE_DEFAULT
    stop_pct: float | None = None
    keep_lots: int = 0


def _bars(rows: list[dict]) -> list[engine.Bar]:
    return [
        engine.Bar(
            date=r["date"],
            open=r["open"],
            high=r["high"],
            low=r["low"],
            close=r["close"],
            prev_close=r.get("prev_close"),
            adj_factor=r.get("adj_factor") or 1.0,
        )
        for r in rows
    ]


def _load_meta(code: str, refresh: bool = False) -> dict:
    try:
        return sources.ensure_loaded(code, force=refresh)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e


@router.get("/search")
def search(q: str, limit: int = 12) -> dict:
    """模糊搜索: 代码 / 中文名 / 拼音首字母(如 btkj→北特科技, wllx→蔚蓝锂芯)。

    本地索引(全 A 股 + 场内 ETF, 带拼音)命中即返回(毫秒级); 未命中才回退在线联想。
    """
    items = sources.search_symbols(q, max(1, min(limit, 30)))
    return {"items": items, "index": {"size": store.symbol_count(), "age_hours": round(store.symbol_age_hours(), 2)}}


@router.post("/symbols/refresh")
def symbols_refresh() -> dict:
    """手动重建本地标的索引(新股/改名后立即生效; 平时 7 天自动重建一次)。"""
    started = sources.refresh_symbols_async()
    return {"started": started, "size": store.symbol_count()}


@router.get("/instrument")
def instrument(code: str, refresh: bool = False) -> dict:
    """代码校验 + 按需抓取(命中缓存且新鲜时不打外部请求)。"""
    meta = _load_meta(code, refresh)
    return {
        "meta": meta,
        "kline_url": f"/api/grid/kline?code={code}",
        "source": config.SOURCE_RAW,
        "rules_version": config.RULES_VERSION,
    }


@router.get("/kline")
def kline(code: str, start: str | None = None, end: str | None = None) -> dict:
    meta = store.get_meta(code)
    if not meta:
        meta = _load_meta(code)
    rows = store.get_kline(code, start, end)
    return {
        "meta": meta,
        "bars": [
            {
                "date": r["date"],
                "open": r["open"],
                "high": r["high"],
                "low": r["low"],
                "close": r["close"],
                "prev_close": r.get("prev_close"),
                "adj_factor": r.get("adj_factor") or 1.0,
            }
            for r in rows
        ],
    }


@router.post("/plan")
def plan(req: PlanIn) -> dict:
    """定价区间由人选定; 回放开始日必须严格晚于区间终点; 回放期行情不回填参数。"""
    code = (req.code or "").strip()
    if req.sel_start > req.sel_end:
        raise HTTPException(400, "定价区间起点晚于终点")
    if req.replay_start <= req.sel_end:
        raise HTTPException(400, "回放开始日必须严格晚于定价区间终点")
    meta = _load_meta(code)
    rows = store.get_kline(code)
    if not rows:
        raise HTTPException(503, f"{code} 暂无本地日K数据")
    kind = meta.get("kind") or "stock"
    tick = float(meta.get("tick") or config.TICK_STOCK)
    fees = engine.Fees.for_kind(
        kind,
        commission_bp=req.commission_bp,
        slippage_bp=req.slippage_bp,
        stamp_bp=req.stamp_tax_bp,
        min_commission=req.min_commission,
    )
    days = get_trade_days(start=req.sel_start, end=rows[-1]["date"]) or []
    result = engine.build_plan(
        _bars(rows),
        days,
        req.capital,
        fees,
        kind,
        tick,
        req.sel_start,
        req.sel_end,
        req.replay_start,
        stop_mode=req.stop_mode,
        stop_pct=req.stop_pct,
        keep_lots=max(0, min(req.keep_lots, 4)),
    )
    return {
        "meta": meta,
        "fees": {
            "commission_bp": fees.commission * 10000,
            "min_commission": fees.min_commission,
            "slippage_bp": fees.slippage * 10000,
            "stamp_tax_bp": fees.stamp_tax * 10000,
            "capital": req.capital,
        },
        "plan": result,
    }


@router.get("/saved")
def saved_list() -> dict:
    """已保存的"标的+区间+参数"方案(可多个, 前端像 ETF 选择器那样切换)。"""
    return {"items": store.list_saved()}


@router.post("/saved")
def saved_create(req: SavedIn) -> dict:
    code = (req.code or "").strip()
    ok, _kind, reason = sources.classify(code)
    if not ok:
        raise HTTPException(400, reason)
    if req.sel_start > req.sel_end:
        raise HTTPException(400, "定价区间起点晚于终点")
    if req.replay_start <= req.sel_end:
        raise HTTPException(400, "回放开始日必须严格晚于定价区间终点")
    meta = store.get_meta(code)
    title = (req.title or "").strip() or f"{req.name or (meta or {}).get('name') or code} {req.sel_start}~{req.sel_end}"
    item = req.model_dump()
    item.update({"code": code, "title": title, "name": req.name or (meta or {}).get("name") or code})
    return {"item": store.create_saved(item)}


@router.delete("/saved/{item_id}")
def saved_delete(item_id: int) -> dict:
    if not store.delete_saved(item_id):
        raise HTTPException(404, "方案不存在")
    return {"ok": True}
