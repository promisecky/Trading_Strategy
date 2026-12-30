"""今日页换仓读模型：区分今日模拟换仓、今日正式换仓与最近一次正式换仓。

只读口径（不写任何表、不计算 preview）：
- 今日已结算：读当日 official；若当日为实际换仓日，返回今日正式换仓；
- 今日未结算且在交易时段：读定时任务物化的对应策略 preview 快照
  （全天候 `allweather_preview` / 纯进攻 `pure_attack_preview`）：
    * preview 显示实际换仓 → 今日模拟换仓（不落库）；
    * 今日为轮动日但被阻断/尚未换仓 → 今日轮动日等待/阻断；
- 其余情况：读截至今日最近一次 `is_rebalance=1` 的正式记录；
- 14:30–15:00 只是换仓提示窗口（前端提示用户），不是落库时点。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.application.queries.today.common import rebalance_calendar
from pentad.core.db import get_conn
from pentad.finance.allweather_api import (
    ATTACK_CASH,
    PURE_ATTACK,
    PURE_DEFENSE,
    reason_text,
)
from pentad.finance.today_api import (
    ATTACK_CASH_PREVIEW_KIND,
    PREVIEW_KIND,
    PURE_ATTACK_PREVIEW_KIND,
    PURE_DEFENSE_PREVIEW_KIND,
)

EXECUTION_WINDOW_START = "14:30"
EXECUTION_WINDOW_END = "15:00"
_EXECUTION_START_HM = (14, 30)
_EXECUTION_END_HM = (15, 0)


@dataclass(frozen=True)
class RebalanceWindow:
    """换仓提示窗口状态；由服务端时间统一计算。"""

    phase: str
    start: str = EXECUTION_WINDOW_START
    end: str = EXECUTION_WINDOW_END

    def to_dict(self) -> dict[str, str]:
        return {"phase": self.phase, "start": self.start, "end": self.end}


@dataclass(frozen=True)
class RebalanceTrade:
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
    day_return: float | None = None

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
class RebalancePosition:
    code: str
    name: str | None
    sleeve: str | None
    weight: float
    close: float | None
    price_date: str | None
    stale: bool
    entry_date: str | None
    day_return: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "sleeve": self.sleeve,
            "weight": self.weight,
            "close": self.close,
            "price_date": self.price_date,
            "stale": self.stale,
            "entry_date": self.entry_date,
            "day_return": self.day_return,
        }


@dataclass(frozen=True)
class RebalancePnlRow:
    """换仓日开盘前持仓的当日 PnL（用于右卡还原完整换仓明细）。"""

    code: str
    name: str | None
    sleeve: str | None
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
class RebalanceWarning:
    code: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "text": self.text}


@dataclass(frozen=True)
class RebalanceData:
    """右卡完整数据；mode 决定展示今日模拟/正式换仓或最近一次历史换仓。"""

    mode: str
    date: str | None
    is_today: bool
    is_due: bool
    is_rebalance: bool
    rebalance_kind: str | None
    reason: str | None
    reason_text: str | None
    state_before: str | None
    state: str | None
    regime: str | None
    nav: float | None
    day_return: float | None
    contribution_sum: float | None
    cash_weight_start: float | None
    cash_weight: float | None
    turnover: float | None
    trade_count: int
    trades: tuple[RebalanceTrade, ...]
    positions: tuple[RebalancePosition, ...]
    pnl: tuple[RebalancePnlRow, ...]
    warnings: tuple[RebalanceWarning, ...]
    window: RebalanceWindow

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "date": self.date,
            "is_today": self.is_today,
            "is_due": self.is_due,
            "is_rebalance": self.is_rebalance,
            "rebalance_kind": self.rebalance_kind,
            "reason": self.reason,
            "reason_text": self.reason_text,
            "state_before": self.state_before,
            "state": self.state,
            "regime": self.regime,
            "nav": self.nav,
            "day_return": self.day_return,
            "contribution_sum": self.contribution_sum,
            "cash_weight_start": self.cash_weight_start,
            "cash_weight": self.cash_weight,
            "turnover": self.turnover,
            "trade_count": self.trade_count,
            "trades": [item.to_dict() for item in self.trades],
            "positions": [item.to_dict() for item in self.positions],
            "pnl": [item.to_dict() for item in self.pnl],
            "warnings": [item.to_dict() for item in self.warnings],
            "window": self.window.to_dict(),
        }


@dataclass(frozen=True)
class TodayRebalanceSection:
    """换仓 section；调仓日历字段由今日总览的 calendar 统一提供。"""

    source: str
    as_of: str | None
    data: RebalanceData

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "as_of": self.as_of,
            "data": self.data.to_dict(),
        }


@dataclass(frozen=True)
class _PayloadView:
    """从 preview / official payload 边界解析出的统一字段。"""

    date: str | None
    is_due: bool
    is_rebalance: bool
    reason: str | None
    reason_text: str | None
    state_before: str | None
    state: str | None
    regime: str | None
    nav: float | None
    day_return: float | None
    contribution_sum: float | None
    cash_weight_start: float | None
    cash_weight: float | None
    turnover: float | None
    trades: tuple[RebalanceTrade, ...]
    positions: tuple[RebalancePosition, ...]
    pnl: tuple[RebalancePnlRow, ...]
    warnings: tuple[RebalanceWarning, ...]


_EMPTY_VIEW = _PayloadView(
    date=None,
    is_due=False,
    is_rebalance=False,
    reason=None,
    reason_text=None,
    state_before=None,
    state=None,
    regime=None,
    nav=None,
    day_return=None,
    contribution_sum=None,
    cash_weight_start=None,
    cash_weight=None,
    turnover=None,
    trades=(),
    positions=(),
    pnl=(),
    warnings=(),
)
_PLANNED_VIEW = _PayloadView(
    date=None,
    is_due=True,
    is_rebalance=False,
    reason=None,
    reason_text=None,
    state_before=None,
    state=None,
    regime=None,
    nav=None,
    day_return=None,
    contribution_sum=None,
    cash_weight_start=None,
    cash_weight=None,
    turnover=None,
    trades=(),
    positions=(),
    pnl=(),
    warnings=(),
)


def _float_or_none(value: Any) -> float | None:
    return float(value) if value is not None else None


def _parse_trade(row: Mapping[str, Any]) -> RebalanceTrade:
    reason = str(row.get("reason") or "")
    return RebalanceTrade(
        seq=int(row.get("seq") or 0),
        code=str(row.get("code") or ""),
        name=None if row.get("name") is None else str(row["name"]),
        action=str(row.get("action") or ""),
        prev_weight=float(row.get("prev_weight") or 0.0),
        target_weight=float(row.get("target_weight") or 0.0),
        delta_weight=float(row.get("delta_weight") or 0.0),
        price=_float_or_none(row.get("price")),
        price_date=None if row.get("price_date") is None else str(row["price_date"]),
        stale=bool(row.get("stale")),
        reason=reason,
        reason_text=str(row.get("reason_text") or reason_text(reason)),
        day_return=_float_or_none(row.get("day_return")),
    )


def _parse_position(row: Mapping[str, Any]) -> RebalancePosition:
    return RebalancePosition(
        code=str(row.get("code") or ""),
        name=None if row.get("name") is None else str(row["name"]),
        sleeve=None if row.get("sleeve") is None else str(row["sleeve"]),
        weight=float(row.get("weight") or 0.0),
        close=_float_or_none(row.get("close")),
        price_date=None if row.get("price_date") is None else str(row["price_date"]),
        stale=bool(row.get("stale")),
        entry_date=None if row.get("entry_date") is None else str(row["entry_date"]),
        day_return=_float_or_none(row.get("day_return")),
    )


def _parse_warning(row: Mapping[str, Any]) -> RebalanceWarning:
    return RebalanceWarning(
        code=str(row.get("code") or ""),
        text=str(row.get("text") or ""),
    )


def _parse_pnl(row: Mapping[str, Any]) -> RebalancePnlRow:
    return RebalancePnlRow(
        code=str(row.get("code") or ""),
        name=None if row.get("name") is None else str(row["name"]),
        sleeve=None if row.get("sleeve") is None else str(row["sleeve"]),
        weight_start=float(row.get("weight_start") or 0.0),
        close_start=_float_or_none(row.get("close_start")),
        close_end=_float_or_none(row.get("close_end")),
        day_return=float(row.get("day_return") or 0.0),
        contribution=float(row.get("contribution") or 0.0),
        stale=bool(row.get("stale")),
    )


def _parse_rows(rows: Any, parser: Any) -> tuple[Any, ...]:
    if not isinstance(rows, list):
        return ()
    return tuple(parser(row) for row in rows if isinstance(row, Mapping))


def _view_from_payload(payload: Mapping[str, Any]) -> _PayloadView:
    raw_reason = payload.get("reason")
    reason = None if raw_reason is None else str(raw_reason)
    raw_reason_text = payload.get("reason_text")
    reason_label = (
        None if reason is None else str(raw_reason_text or reason_text(reason))
    )
    raw_date = payload.get("date")
    return _PayloadView(
        date=str(raw_date)[:10] if raw_date else None,
        is_due=bool(payload.get("is_due")),
        is_rebalance=bool(payload.get("is_rebalance")),
        reason=reason,
        reason_text=reason_label,
        state_before=(
            None if payload.get("state_before") is None else str(payload["state_before"])
        ),
        state=None if payload.get("state") is None else str(payload["state"]),
        regime=None if payload.get("regime") is None else str(payload["regime"]),
        nav=_float_or_none(payload.get("nav")),
        day_return=_float_or_none(payload.get("day_return")),
        contribution_sum=_float_or_none(payload.get("contribution_sum")),
        cash_weight_start=_float_or_none(payload.get("cash_weight_start")),
        cash_weight=_float_or_none(payload.get("cash_weight")),
        turnover=_float_or_none(payload.get("turnover")),
        trades=_parse_rows(payload.get("trades"), _parse_trade),
        positions=_parse_rows(payload.get("positions"), _parse_position),
        pnl=_parse_rows(payload.get("pnl"), _parse_pnl),
        warnings=_parse_rows(payload.get("warnings"), _parse_warning),
    )


def _window_phase(
    moment: datetime,
    *,
    is_today_rebalance: bool,
    settled: bool,
) -> str:
    if not is_today_rebalance:
        return "not_rebalance_day"
    if settled:
        return "settled"
    hm = (moment.hour, moment.minute)
    if hm >= _EXECUTION_END_HM:
        return "closed_waiting"
    if hm >= _EXECUTION_START_HM:
        return "execution_window"
    return "pre_window"


def _rebalance_kind(is_due: bool, is_rebalance: bool, reason: str | None) -> str | None:
    if not is_rebalance:
        return None
    if reason in ("initial_buy", "defense_exit"):
        return "entry"
    if reason == "defense_enter":
        return "defense_switch"
    if is_due:
        return "scheduled"
    return "immediate"


def _as_of_payload(payload: Mapping[str, Any], fallback: str | None) -> str | None:
    for key in ("generated_at", "created_at", "date"):
        value = payload.get(key)
        if value:
            return str(value)
    return fallback


def _data_from_view(
    *,
    mode: str,
    date: str | None,
    is_today: bool,
    view: _PayloadView,
    phase: str,
) -> RebalanceData:
    return RebalanceData(
        mode=mode,
        date=date,
        is_today=is_today,
        is_due=view.is_due,
        is_rebalance=view.is_rebalance,
        rebalance_kind=_rebalance_kind(view.is_due, view.is_rebalance, view.reason),
        reason=view.reason,
        reason_text=view.reason_text,
        state_before=view.state_before,
        state=view.state,
        regime=view.regime,
        nav=view.nav,
        day_return=view.day_return,
        contribution_sum=view.contribution_sum,
        cash_weight_start=view.cash_weight_start,
        cash_weight=view.cash_weight,
        turnover=view.turnover,
        trade_count=len(view.trades),
        trades=view.trades,
        positions=view.positions,
        pnl=view.pnl,
        warnings=view.warnings,
        window=RebalanceWindow(phase=phase),
    )


def _section(
    *,
    source: str,
    as_of: str | None,
    data: RebalanceData,
) -> TodayRebalanceSection:
    return TodayRebalanceSection(source=source, as_of=as_of, data=data)


def _official_today(
    api: Any,
    today: str,
    strategy: str | None = None,
) -> Mapping[str, Any] | None:
    official = (
        api.latest_official(today)
        if strategy is None
        else api.latest_strategy_official(strategy, today)
    )
    if not isinstance(official, Mapping):
        return None
    if str(official.get("date") or "")[:10] != today:
        return None
    return official


def _preview_today(
    readers: Readers,
    conn: sqlite3.Connection,
    today: str,
    preview_kind: str = PREVIEW_KIND,
) -> tuple[Mapping[str, Any], str | None] | None:
    snapshot = readers.today.latest_snapshot(conn, preview_kind, today)
    if snapshot is None:
        return None
    payload = snapshot.get("payload")
    if not isinstance(payload, Mapping):
        return None
    payload_date = str(payload.get("date") or "")[:10]
    if payload_date and payload_date != today:
        return None
    return payload, snapshot.get("snapshot_at")


def _latest_official_rebalance_section(
    today: str,
    api: Any,
    strategy: str | None = None,
) -> TodayRebalanceSection:
    latest = (
        api.latest_rebalance(today)
        if strategy is None
        else api.latest_strategy_rebalance(strategy, today)
    )
    if not isinstance(latest, Mapping):
        data = _data_from_view(
            mode="empty",
            date=None,
            is_today=False,
            view=_EMPTY_VIEW,
            phase="not_rebalance_day",
        )
        return _section(
            source="none",
            as_of=None,
            data=data,
        )
    view = _view_from_payload(latest)
    data = _data_from_view(
        mode="latest_official",
        date=view.date,
        is_today=False,
        view=view,
        phase="not_rebalance_day",
    )
    return _section(
        source="official",
        as_of=_as_of_payload(latest, view.date),
        data=data,
    )


def _resolve_section(
    readers: Readers,
    moment: datetime,
    today: str,
    conn: sqlite3.Connection,
    calendar_fields: dict[str, Any],
    *,
    strategy: str | None = None,
    preview_kind: str = PREVIEW_KIND,
) -> TodayRebalanceSection:
    api = readers.allweather
    official_today = _official_today(api, today, strategy)
    if official_today is not None:
        view = _view_from_payload(official_today)
        if view.is_rebalance:
            phase = _window_phase(moment, is_today_rebalance=True, settled=True)
            data = _data_from_view(
                mode="official_today",
                date=today,
                is_today=True,
                view=view,
                phase=phase,
            )
            return _section(
                source="official",
                as_of=_as_of_payload(official_today, today),
                data=data,
            )
        if view.is_due:
            data = _data_from_view(
                mode="planned_today",
                date=today,
                is_today=True,
                view=view,
                phase="settled",
            )
            return _section(
                source="official",
                as_of=_as_of_payload(official_today, today),
                data=data,
            )
        return _latest_official_rebalance_section(today, api, strategy)

    trading_day = readers.calendar.is_trading_day(today)
    fixed_node = bool(calendar_fields.get("is_rebalance_day"))
    if trading_day:
        preview = _preview_today(readers, conn, today, preview_kind)
        if preview is not None:
            payload, snapshot_at = preview
            view = _view_from_payload(payload)
            if view.is_rebalance:
                phase = _window_phase(
                    moment, is_today_rebalance=True, settled=False
                )
                data = _data_from_view(
                    mode="simulated_today",
                    date=today,
                    is_today=True,
                    view=view,
                    phase=phase,
                )
                return _section(
                    source="preview",
                    as_of=_as_of_payload(payload, snapshot_at),
                    data=data,
                )
            if view.is_due:
                phase = _window_phase(
                    moment, is_today_rebalance=True, settled=False
                )
                data = _data_from_view(
                    mode="planned_today",
                    date=today,
                    is_today=True,
                    view=view,
                    phase=phase,
                )
                return _section(
                    source="preview",
                    as_of=_as_of_payload(payload, snapshot_at),
                    data=data,
                )
            return _latest_official_rebalance_section(today, api, strategy)
        if fixed_node:
            phase = _window_phase(moment, is_today_rebalance=True, settled=False)
            data = _data_from_view(
                mode="planned_today",
                date=today,
                is_today=True,
                view=_PLANNED_VIEW,
                phase=phase,
            )
            return _section(
                source="calendar",
                as_of=None,
                data=data,
            )
    return _latest_official_rebalance_section(today, api, strategy)


def rebalance(
    readers: Readers,
    now: datetime | None = None,
    *,
    calendar_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """今日页换仓 section（只读）：定时 preview / 正式换仓 / 最近正式换仓。

    ``calendar_fields`` 可由总览聚合层传入，避免重复计算调仓日历；只影响内部
    轮动/建仓节点判断，不在本 section 输出（日历字段统一在总览的 ``calendar``）。
    """
    moment = now or datetime.now()
    today = moment.date().isoformat()
    conn = get_conn()
    fields = calendar_fields if calendar_fields is not None else rebalance_calendar(readers, today)
    section = _resolve_section(readers, moment, today, conn, fields)
    return section.to_dict()


def pure_attack_rebalance(
    readers: Readers,
    now: datetime | None = None,
    *,
    calendar_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """纯进攻换仓 section（只读）：盘中读 pure_attack_preview，其余读正式换仓记录。

    与全天候共享轮动/建仓日历和返回结构，但只读取 pure_attack 的正式记录/预览快照，
    不混用全天候持仓；不写数据库、不计算 preview。
    """
    moment = now or datetime.now()
    today = moment.date().isoformat()
    conn = get_conn()
    fields = calendar_fields if calendar_fields is not None else rebalance_calendar(readers, today)
    section = _resolve_section(
        readers,
        moment,
        today,
        conn,
        fields,
        strategy=PURE_ATTACK,
        preview_kind=PURE_ATTACK_PREVIEW_KIND,
    )
    return section.to_dict()


def pure_defense_rebalance(
    readers: Readers,
    now: datetime | None = None,
    *,
    calendar_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """纯防守换仓 section（只读）：盘中读 pure_defense_preview，其余读正式换仓记录；不写库。"""
    moment = now or datetime.now()
    today = moment.date().isoformat()
    conn = get_conn()
    fields = calendar_fields if calendar_fields is not None else rebalance_calendar(readers, today)
    section = _resolve_section(
        readers,
        moment,
        today,
        conn,
        fields,
        strategy=PURE_DEFENSE,
        preview_kind=PURE_DEFENSE_PREVIEW_KIND,
    )
    return section.to_dict()


def attack_cash_rebalance(
    readers: Readers,
    now: datetime | None = None,
    *,
    calendar_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """牛攻熊空换仓 section（只读）：盘中读 attack_cash_preview，其余读正式换仓记录；不写库。"""
    moment = now or datetime.now()
    today = moment.date().isoformat()
    conn = get_conn()
    fields = calendar_fields if calendar_fields is not None else rebalance_calendar(readers, today)
    section = _resolve_section(
        readers,
        moment,
        today,
        conn,
        fields,
        strategy=ATTACK_CASH,
        preview_kind=ATTACK_CASH_PREVIEW_KIND,
    )
    return section.to_dict()
