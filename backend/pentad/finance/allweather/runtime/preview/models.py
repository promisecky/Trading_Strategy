"""全天候今日预估的数据结构：请求、内部输入与展示结果（冻结 dataclass）。

外部 JSON / snapshot payload 只在两个边界出现：
- 入口：`PreviewRequest.from_payloads(...)` 把今日快照 dict 解析成强类型输入；
- 出口：`PreviewResult.to_dict()` 把强类型结果序列化成前端/快照使用的 JSON dict。
preview/facts.py、preview/payload.py、preview/runner.py 与 service 内部均直接使用这里的结构。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pentad.finance.allweather.engine.models import DayFacts, EngineState


@dataclass(frozen=True)
class PreviewMarketInput:
    """盘中宏观 snapshot 中与全天候预估相关的字段。"""

    trade_date: str | None = None
    breadth60: float | None = None
    hs300_price: float | None = None
    up_ratio_ma10: float | None = None
    live: bool = False
    quote_as_of: str | None = None

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any] | None) -> PreviewMarketInput:
        data = payload if isinstance(payload, Mapping) else {}
        raw_date = data.get("trade_date")
        breadth = data.get("breadth60")
        hs300 = data.get("hs300")
        hs300_price = hs300.get("price") if isinstance(hs300, Mapping) else None
        up_ratio = data.get("up_ratio_ma10")
        quote_as_of = data.get("quote_as_of")
        return cls(
            trade_date=str(raw_date or "")[:10] or None,
            breadth60=None if breadth is None else float(breadth),
            hs300_price=None if hs300_price is None else float(hs300_price),
            up_ratio_ma10=None if up_ratio is None else float(up_ratio),
            live=bool(data.get("live")),
            quote_as_of=None if quote_as_of is None else str(quote_as_of),
        )


@dataclass(frozen=True)
class PreviewRankingRow:
    """排名 payload 中的一行；进攻行只用 attack_*，防御行只用 rank/selected/vol 等。"""

    code: str
    attack_rank: int | None = None
    attack_score: float | None = None
    rank: int | None = None
    name: str | None = None
    score: float | None = None
    selected: bool = False
    vol: float | int | None = None
    theme: str | None = None

    @classmethod
    def from_payload(cls, row: Mapping[str, Any]) -> PreviewRankingRow:
        attack_rank = row.get("attack_rank")
        attack_score = row.get("attack_score")
        rank = row.get("rank")
        name = row.get("name")
        score = row.get("score")
        theme = row.get("theme")
        return cls(
            code=str(row["code"]),
            attack_rank=None if attack_rank is None else int(attack_rank),
            attack_score=None if attack_score is None else float(attack_score),
            rank=None if rank is None else int(rank),
            name=None if name is None else str(name),
            score=None if score is None else float(score),
            selected=bool(row.get("selected")),
            vol=row.get("vol"),
            theme=None if theme is None else str(theme),
        )


@dataclass(frozen=True)
class PreviewRankingPayload:
    """进攻或防御排名 payload 的类型化视图。

    `present` 区分“没提供排名快照”和“提供了快照但排名为空”：
    前者对应事实层的 missing，后者对应 empty，避免空排名被误判为缺失。
    """

    trade_date: str | None = None
    live: bool = False
    rows: tuple[PreviewRankingRow, ...] = ()
    present: bool = False

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any] | None) -> PreviewRankingPayload:
        if not isinstance(payload, Mapping):
            return cls()
        inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
        raw_rows = list(inner.get("rows") or [])
        raw_date = payload.get("trade_date")
        return cls(
            trade_date=str(raw_date or "")[:10] or None,
            live=bool(inner.get("live")),
            rows=tuple(PreviewRankingRow.from_payload(row) for row in raw_rows),
            present=bool(payload),
        )


@dataclass(frozen=True)
class PreviewQuote:
    """统一盘中行情批次中的单只现价；time 为上游行情时间。

    prev_close 是上游已按除权调整的昨收，用于除权日当日收益计算。
    """

    price: float
    time: str | None = None
    prev_close: float | None = None

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any] | None) -> PreviewQuote | None:
        if not isinstance(payload, Mapping):
            return None
        raw_price = payload.get("price")
        if (
            isinstance(raw_price, bool)
            or not isinstance(raw_price, (int, float))
            or float(raw_price) <= 0
        ):
            return None
        raw_time = payload.get("time")
        raw_prev = payload.get("prev_close")
        prev_close = (
            float(raw_prev)
            if not isinstance(raw_prev, bool)
            and isinstance(raw_prev, (int, float))
            and float(raw_prev) > 0
            else None
        )
        return cls(
            price=float(raw_price),
            time=None if raw_time is None else str(raw_time),
            prev_close=prev_close,
        )


def quotes_from_payload(
    payload: Mapping[str, Any] | None,
) -> dict[str, PreviewQuote] | None:
    """把原始实时行情映射转换为类型化批次；None 表示未提供批次。"""
    if payload is None:
        return None
    quotes: dict[str, PreviewQuote] = {}
    for code, raw in payload.items():
        quote = PreviewQuote.from_payload(raw)
        if quote is not None:
            quotes[str(code)] = quote
    return quotes


@dataclass(frozen=True)
class PreviewRequest:
    """一次盘中预估的完整请求：日期 + 宏观/排名输入快照 + 可选统一行情批次。"""

    day: str
    market: PreviewMarketInput = field(default_factory=PreviewMarketInput)
    attack: PreviewRankingPayload = field(default_factory=PreviewRankingPayload)
    defense: PreviewRankingPayload = field(default_factory=PreviewRankingPayload)
    quotes: Mapping[str, PreviewQuote] | None = None
    # allweather 为正式全天候；pure_attack/pure_defense/attack_cash 为伴生策略预估。
    strategy: str = "allweather"

    @classmethod
    def from_payloads(
        cls,
        day: str,
        *,
        market: Mapping[str, Any] | None = None,
        attack_payload: Mapping[str, Any] | None = None,
        defense_payload: Mapping[str, Any] | None = None,
        quotes: Mapping[str, Any] | None = None,
        strategy: str = "allweather",
    ) -> PreviewRequest:
        return cls(
            day=day,
            market=PreviewMarketInput.from_payload(market),
            attack=PreviewRankingPayload.from_payload(attack_payload),
            defense=PreviewRankingPayload.from_payload(defense_payload),
            quotes=quotes_from_payload(quotes),
            strategy=strategy,
        )


@dataclass(frozen=True)
class PreviewInput:
    """完成断点检查与事实组装后的引擎输入。"""

    state: EngineState
    facts: DayFacts
    market: PreviewMarketInput
    macro_source: str
    ranking_dates: frozenset[str]
    ranking_live: bool
    strategy: str = "allweather"


@dataclass(frozen=True)
class PreviewBlocked:
    """无法开始预估时的阻断信息（交易日历缺失或 checkpoint 不连续）。"""

    reason: str
    previous_day: str | None = None
    state_date: str | None = None


@dataclass(frozen=True)
class PreviewWarning:
    """数据质量提示行。"""

    code: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "text": self.text}


@dataclass(frozen=True)
class PreviewSkipped:
    code: str
    name: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "name": self.name}


@dataclass(frozen=True)
class PreviewPnlRow:
    code: str
    name: str | None
    sleeve: str
    weight_start: float
    close_start: float | None
    close_end: float | None
    day_return: float
    contribution: float
    stale: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "sleeve": self.sleeve,
            "weight_start": self.weight_start,
            "close_start": self.close_start,
            "close_end": self.close_end,
            "day_return": self.day_return,
            "contribution": self.contribution,
            "stale": self.stale,
        }


@dataclass(frozen=True)
class PreviewPosition:
    code: str
    name: str | None
    weight: float
    close: float | None
    price_date: str | None
    entry_date: str | None
    day_return: float | None
    stale: bool
    sleeve: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "weight": self.weight,
            "close": self.close,
            "price_date": self.price_date,
            "entry_date": self.entry_date,
            "day_return": self.day_return,
            "stale": self.stale,
            "sleeve": self.sleeve,
        }


@dataclass(frozen=True)
class PreviewTrade:
    seq: int
    code: str
    name: str | None
    action: str
    prev_weight: float
    target_weight: float
    delta_weight: float
    price: float | None
    price_date: str | None
    stale: bool
    reason: str
    reason_text: str
    day_return: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "code": self.code,
            "name": self.name,
            "action": self.action,
            "prev_weight": self.prev_weight,
            "target_weight": self.target_weight,
            "delta_weight": self.delta_weight,
            "price": self.price,
            "price_date": self.price_date,
            "stale": self.stale,
            "reason": self.reason,
            "reason_text": self.reason_text,
            "day_return": self.day_return,
        }


@dataclass(frozen=True)
class PreviewResult:
    """今日预估的强类型结果；`to_dict()` 输出与旧版完全一致的 JSON payload。"""

    status: str
    engine_rule_version: str | None
    date: str
    previous_state_date: str | None
    facts_mode: str
    macro_source: str
    ranking_source: str
    ranking_date: str | None
    state_before: str | None
    state: str | None
    regime: str | None
    is_due: bool | None
    days_since_rebalance: int | None
    is_rebalance: bool
    reason: str
    reason_text: str
    nav_start: float | None
    nav: float | None
    day_return: float | None
    contribution_sum: float | None
    cash_weight_start: float | None
    cash_weight: float | None
    overlay_exposure_start: float | None
    overlay_exposure: float | None
    overlay_vol20: float | None
    theme_risk_multiplier: float | None
    turnover: float
    last_rebalance_date: str | None
    last_rebalance_date_start: str | None
    trade_count: int
    data_status: str
    data_note: str
    warnings: tuple[PreviewWarning, ...]
    skipped: tuple[PreviewSkipped, ...]
    quote_as_of: str | None
    price_mode: str
    pnl: tuple[PreviewPnlRow, ...]
    positions: tuple[PreviewPosition, ...]
    # 当前实际持仓（换仓前的上一正式日持仓按盘中价盯市）；换仓日 positions 是模拟目标，
    # held_positions 仍保留真实持仓，供今日页实时观察。
    held_positions: tuple[PreviewPosition, ...]
    held_cash_weight: float | None
    trades: tuple[PreviewTrade, ...]
    generated_at: str
    previous_day: str | None = None
    state_date: str | None = None
    is_blocked: bool = False
    # 决策所用的危险象限标志（宏观事实透传，供今日页流水线展示“为什么判熊/出清”）
    macro_risk_condition: bool | None = None
    # 今日拆分观察：D 是否为有效拆分 T+1、当前持仓命中惩罚的代码（供今日页“插队”观察项）
    split_trigger: bool = False
    split_hit_codes: tuple[str, ...] = ()
    split_consensus_active: bool | None = None
    split_consensus_industries: tuple[str, ...] = ()
    split_consensus_market_factor: float | None = None
    split_consensus_industry_factor: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """序列化给前端/快照的 JSON 结构；字段与旧 dict 版本保持完全一致。"""
        if self.is_blocked:
            return {
                "status": self.status,
                "data_status": self.data_status,
                "reason": self.reason,
                "reason_text": self.reason_text,
                "date": self.date,
                "previous_state_date": self.previous_state_date,
                "previous_day": self.previous_day,
                "state_date": self.state_date,
                "facts_mode": self.facts_mode,
                "macro_source": self.macro_source,
                "ranking_source": self.ranking_source,
                "ranking_date": self.ranking_date,
                "state_before": self.state_before,
                "state": self.state,
                "regime": self.regime,
                "macro_risk_condition": self.macro_risk_condition,
                "split_trigger": self.split_trigger,
                "split_hit_codes": list(self.split_hit_codes),
                "is_due": self.is_due,
                "days_since_rebalance": self.days_since_rebalance,
                "is_rebalance": self.is_rebalance,
                "nav_start": self.nav_start,
                "nav": self.nav,
                "day_return": self.day_return,
                "contribution_sum": self.contribution_sum,
                "cash_weight_start": self.cash_weight_start,
                "cash_weight": self.cash_weight,
                "overlay_exposure_start": self.overlay_exposure_start,
                "overlay_exposure": self.overlay_exposure,
                "overlay_vol20": self.overlay_vol20,
                "theme_risk_multiplier": self.theme_risk_multiplier,
                "split_consensus_active": self.split_consensus_active,
                "split_consensus_industries": list(self.split_consensus_industries),
                "split_consensus_market_factor": self.split_consensus_market_factor,
                "split_consensus_industry_factor": self.split_consensus_industry_factor,
                "turnover": self.turnover,
                "trade_count": self.trade_count,
                "data_note": self.data_note,
                "warnings": [item.to_dict() for item in self.warnings],
                "skipped": [item.to_dict() for item in self.skipped],
                "pnl": [item.to_dict() for item in self.pnl],
                "positions": [item.to_dict() for item in self.positions],
                "held_positions": [item.to_dict() for item in self.held_positions],
                "held_cash_weight": self.held_cash_weight,
                "trades": [item.to_dict() for item in self.trades],
                "quote_as_of": self.quote_as_of,
                "price_mode": self.price_mode,
                "generated_at": self.generated_at,
            }
        return {
            "status": self.status,
            "engine_rule_version": self.engine_rule_version,
            "date": self.date,
            "previous_state_date": self.previous_state_date,
            "facts_mode": self.facts_mode,
            "macro_source": self.macro_source,
            "ranking_source": self.ranking_source,
            "ranking_date": self.ranking_date,
            "state_before": self.state_before,
            "state": self.state,
            "regime": self.regime,
            "macro_risk_condition": self.macro_risk_condition,
            "split_trigger": self.split_trigger,
            "split_hit_codes": list(self.split_hit_codes),
            "is_due": self.is_due,
            "days_since_rebalance": self.days_since_rebalance,
            "is_rebalance": self.is_rebalance,
            "reason": self.reason,
            "reason_text": self.reason_text,
            "nav_start": self.nav_start,
            "nav": self.nav,
            "day_return": self.day_return,
            "contribution_sum": self.contribution_sum,
            "cash_weight_start": self.cash_weight_start,
            "cash_weight": self.cash_weight,
            "overlay_exposure_start": self.overlay_exposure_start,
            "overlay_exposure": self.overlay_exposure,
            "overlay_vol20": self.overlay_vol20,
            "theme_risk_multiplier": self.theme_risk_multiplier,
            "split_consensus_active": self.split_consensus_active,
            "split_consensus_industries": list(self.split_consensus_industries),
            "split_consensus_market_factor": self.split_consensus_market_factor,
            "split_consensus_industry_factor": self.split_consensus_industry_factor,
            "turnover": self.turnover,
            "last_rebalance_date": self.last_rebalance_date,
            "last_rebalance_date_start": self.last_rebalance_date_start,
            "trade_count": self.trade_count,
            "data_status": self.data_status,
            "data_note": self.data_note,
            "warnings": [item.to_dict() for item in self.warnings],
            "skipped": [item.to_dict() for item in self.skipped],
            "quote_as_of": self.quote_as_of,
            "price_mode": self.price_mode,
            "pnl": [item.to_dict() for item in self.pnl],
            "positions": [item.to_dict() for item in self.positions],
            "held_positions": [item.to_dict() for item in self.held_positions],
            "held_cash_weight": self.held_cash_weight,
            "trades": [item.to_dict() for item in self.trades],
            "generated_at": self.generated_at,
        }
