"""引擎决策、执行与日度结果对象。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from pentad.finance.allweather.engine.models.facts import MacroDay
from pentad.finance.allweather.engine.models.state import EngineState, Holding


@dataclass(frozen=True)
class PnlRow:
    date: str
    code: str
    name: str | None
    weight_start: float
    close_start: float | None
    close_end: float | None
    day_return: float
    contribution: float
    stale: bool = False
    sleeve: str = ""


@dataclass(frozen=True)
class Trade:
    date: str
    seq: int
    code: str
    name: str | None
    action: str  # buy / sell
    prev_weight: float
    target_weight: float
    delta_weight: float
    price: float | None
    price_date: str | None
    stale: bool
    reason: str


@dataclass(frozen=True)
class MarkResult:
    day_return: float
    cash_weight: float
    pnl: tuple[PnlRow, ...]
    drifted: tuple[Holding, ...]


@dataclass(frozen=True)
class Decision:
    target_state: str
    is_rebalance: bool
    reason: str


@dataclass(frozen=True)
class Target:
    weights: Mapping[str, float]
    status: str = "ok"
    note: str = ""


@dataclass(frozen=True)
class RebalanceResult:
    positions: tuple[Holding, ...]
    trades: tuple[Trade, ...]
    cash_weight: float
    turnover: float
    status: str = "ok"
    note: str = ""
    skipped: tuple[str, ...] = ()


@dataclass(frozen=True)
class DayResult:
    date: str
    state_before: str
    state: str
    regime: str | None
    is_rebalance: bool
    reason: str
    last_rebalance_date: str | None
    days_since_rebalance: int | None
    is_due: bool
    nav_start: float
    nav: float
    day_return: float
    contribution_sum: float
    cash_weight_start: float
    segment_start_date: str | None
    segment_start_nav: float
    segment_return: float
    closed_segment_return: float | None
    cash_weight: float
    turnover: float
    positions: tuple[Holding, ...]
    pnl: tuple[PnlRow, ...]
    trades: tuple[Trade, ...]
    macro: MacroDay | None
    data_status: str
    data_note: str
    qfq_revision: str | None
    state_after: EngineState
    skipped: tuple[str, ...] = ()
    extras: Mapping[str, float] = field(default_factory=dict)
    overlay_exposure_start: float = 1.0
    overlay_exposure: float = 1.0
    overlay_vol20: float | None = None
    theme_risk_multiplier: float = 1.0
    split_consensus_active: bool = False
    split_consensus_industries: tuple[str, ...] = ()
    split_consensus_market_factor: float = 1.0
    split_consensus_industry_factor: float = 1.0
