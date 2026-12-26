"""引擎状态：进入下一个交易日前的组合快照与初始状态。"""

from __future__ import annotations

from dataclasses import dataclass

ATTACK = "attack"
DEFENSE = "defense"
CASH = "cash"
BULL = "bull"
BEAR = "bear"


@dataclass(frozen=True)
class Holding:
    """收盘后的持仓权重；close 是最后一次有效估值收盘。"""

    code: str
    name: str | None
    weight: float
    close: float | None
    price_date: str | None
    entry_date: str | None = None


@dataclass(frozen=True)
class EngineState:
    """进入下一个交易日前的组合状态。"""

    date: str | None  # 本 checkpoint 对应的交易日（YYYY-MM-DD）；初始状态为 None
    state: str  # 下一交易日起始组合状态：attack / defense / cash
    holdings: tuple[Holding, ...]  # 收盘后持仓明细（代码、权重、估值收盘价、价格日期、建仓日）
    cash_weight: float  # 现金权重（0~1），与持仓权重合计为 1
    nav: float  # 截至 date 收盘的策略单位净值；下一交易日作为 nav_start，初始为 1.0
    last_rebalance_date: str | None  # 最近一次实际换仓日；用于计算距上次换仓天数，初始为 None
    segment_start_date: str | None  # 当前换仓区间起始交易日；用于计算本段收益，初始为 None
    segment_start_nav: float  # 当前换仓区间起点净值；本段收益 = nav / 该值 - 1，初始为 1.0
    overlay_exposure: float = 1.0  # 波动率暴露路径在上一交易日更新后的值（0~1），供下一日 step_exposure 使用


def initial_state(overlay_exposure: float = 1.0) -> EngineState:
    return EngineState(
        date=None,
        state=CASH,
        holdings=(),
        cash_weight=1.0,
        nav=1.0,
        last_rebalance_date=None,
        segment_start_date=None,
        segment_start_nav=1.0,
        overlay_exposure=min(1.0, max(0.0, float(overlay_exposure))),
    )
