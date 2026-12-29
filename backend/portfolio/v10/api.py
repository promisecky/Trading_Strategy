"""五基金信号展示及持仓试算，无券商连接。输入账户只用于本次计算，不写入日志或数据库。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, StrictInt

from base.scheduler import portfolio_update
from portfolio.v10 import service
from portfolio.v10.analysis.follow import Receipt, follow
from portfolio.v10.analysis.inputs import CHINA
from portfolio.v10.analysis.model import NAMES
from portfolio.v10.analysis.planning import plan
from portfolio.v10.analysis.report import bars, report

router = APIRouter(prefix="/api/v10", tags=["五基金 V10"])
MAX_CAPITAL = 1_000_000_000  # 金额以人民币元为单位
MAX_UNITS = 1_000_000_000


class Account(BaseModel):
    date: str
    cash: Decimal = Field(ge=0, le=MAX_CAPITAL, max_digits=12, decimal_places=2)
    units: dict[str, StrictInt]


def _current(leader: bool = False, candidate: bool = False) -> tuple:
    if candidate and leader:
        raise HTTPException(422, "请只选一个组合版本")
    try:
        if candidate:
            return service.current(candidate=True)
        return service.current(leader)
    except (ValueError, ArithmeticError, KeyError, OSError, TypeError, IndexError) as e:
        raise HTTPException(503, "行情或回放校验失败，次日计划已停用") from e


@router.get("/overview")
def overview(response: Response, leader: bool = False, candidate: bool = False) -> dict:
    response.headers["Cache-Control"] = "no-store"
    r, summary, clock = _current(leader, candidate) if leader or candidate else _current()
    return {
        **summary,
        "update": portfolio_update.STATUS.copy(),
        "today": datetime.now(CHINA).date().isoformat(),
        "plan": plan(r, clock),
    }


@router.get("/bars/{code}")
def history(code: str, response: Response) -> dict:
    if code not in NAMES:
        raise HTTPException(404, "非 V10 标的")
    response.headers["Cache-Control"] = "no-store"
    r, _, _ = _current()
    return {"code": code, "items": bars(r, code)}


@router.post("/estimate")
def estimate(account: Account, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    r, _, clock = _current()
    if r.book["dates"][-1] != account.date:
        raise HTTPException(409, "行情已更新，请刷新页面重新核对")
    if set(account.units) != set(NAMES) or any(not 0 <= v <= MAX_UNITS for v in account.units.values()):
        raise HTTPException(422, "请核对全部五只标的的实际可卖份数")
    try:
        return plan(r, clock, account.cash, account.units)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/refresh")
def refresh() -> dict:
    try:
        return portfolio_update.update()
    except (ValueError, ArithmeticError, KeyError, OSError, TypeError, IndexError) as e:
        msg = str(e) if isinstance(e, ValueError) and len(str(e)) < 90 else "增量校验未通过，原数据已保留"
        raise HTTPException(503, msg) from e


class Fill(BaseModel):
    date: str
    code: str
    side: Literal["BUY", "SELL"]
    origin: str
    ordered: StrictInt
    quantity: StrictInt
    price: Decimal = Field(ge=0, max_digits=15, decimal_places=8)
    fee: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class Tracking(BaseModel):
    start_date: str
    budget: StrictInt
    asof: str
    mode: Literal["simulation", "confirmed"]
    receipts: list[Fill]
    leader: bool = False
    candidate: bool = False
    # 未标记的旧客户端保持原排单顺序。已出计划的收盘日也必须保护。
    expiry_after: str | None = None


@router.post("/follow")
def tracking(account: Tracking, response: Response) -> dict:
    """按本机保存的配置重算，未确认的成交绝不以模拟结果补齐。"""
    response.headers["Cache-Control"] = "no-store"
    r, summary, clock = (
        _current(account.leader, account.candidate) if account.leader or account.candidate else _current()
    )
    if r.book["dates"][-1] != account.asof:
        raise HTTPException(409, "行情日期已变更，请重读行情")
    if not 0 < account.budget <= MAX_CAPITAL:
        raise HTTPException(422, "预算应为 1 至 10 亿之间的整数元")
    if account.mode == "simulation" and account.receipts:
        raise HTTPException(422, "模拟账不能混入个人回单")
    cutoff = account.expiry_after
    if cutoff is not None and (not account.candidate or cutoff < account.start_date or cutoff not in r.book["dates"]):
        raise HTTPException(422, "续单规则切换日必须为 R32-I 账户已覆盖的交易日")
    fills = [Receipt(**vars(x)) for x in account.receipts] if account.mode == "confirmed" else None
    try:
        result, awaiting = follow(r, account.start_date, account.budget, fills, expiry_after=cutoff)
        reference = None
        if fills is not None:
            # 只对照同起点、同截止日的净值，未核对期间不引入模拟盈亏。
            simulation, _ = follow(result, account.start_date, account.budget, expiry_after=cutoff)
            reference = simulation.book["ledger"][-1]["value"]
        recommendation = plan(result, clock)
        if awaiting:
            recommendation.update(blocked="存在尚未核对的历史委托，核对后才能继续计算", rows=[])
        return {
            **report(result),
            "plan": recommendation,
            "observed": summary["observed"],
            "reference": reference,
            "mode": account.mode,
            "expiry_after": cutoff,
            "awaiting": awaiting,
            "market_date": account.asof,
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ArithmeticError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(503, "跟投账本核验未通过，已停用计划") from exc
