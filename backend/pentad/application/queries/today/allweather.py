"""全天候 section：最新正式记录与今日策略视图（preview/official 模式）。

同一组读取逻辑也用于纯进攻伴生策略（读取 strategy_* 表与 pure_attack_preview 快照）；
伴生策略的预估由盘中快照任务与全天候同批生成，不在此处计算。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pentad.application.queries.readers import Readers
from pentad.application.queries.today.common import _now, _today
from pentad.application.queries.today.status import status
from pentad.core.db import get_conn
from pentad.finance.allweather_api import ATTACK_CASH, PURE_ATTACK, PURE_DEFENSE
from pentad.finance.today_api import (
    ATTACK_CASH_PREVIEW_KIND,
    PREVIEW_KIND,
    PURE_ATTACK_PREVIEW_KIND,
    PURE_DEFENSE_PREVIEW_KIND,
)


def _load_official(readers: Readers, strategy: str | None, today: str) -> dict[str, Any] | None:
    api = readers.allweather
    if strategy is None:
        return api.latest_official(today)
    return api.latest_strategy_official(strategy, today)


def _official_section(readers: Readers, now: datetime | None, strategy: str | None) -> dict[str, Any]:
    moment = _now(now)
    today = _today(moment)
    official_data = _load_official(readers, strategy, today)
    return {
        "source": "official",
        "as_of": (official_data or {}).get("created_at") or (official_data or {}).get("date"),
        "data": official_data,
    }


def _strategy_section(
    readers: Readers,
    now: datetime | None,
    *,
    strategy: str | None,
    preview_kind: str,
) -> dict[str, Any]:
    """读取今日策略视图：已结算用 official；盘中只读已物化的对应策略 preview 快照。

    返回附带 `flips`：当日盘中 preview 的判定跳变统计（快照 <2 份为 None），
    供流水线卡展示“今日已跳变 N 次”；只读快照表，不重算 preview。
    """
    moment = _now(now)
    today = _today(moment)
    status_data = status(readers, now=moment)

    if status_data["mode"] == "settled":
        official_data = _load_official(readers, strategy, today)
        return {
            "mode": "official",
            "source": "official",
            "as_of": (official_data or {}).get("created_at"),
            "preview": None,
            "flips": _decision_flips(readers, get_conn(), today),
        }

    calendar = readers.calendar
    if calendar.is_trading_day(today) and status_data["session"] != "pre_open":
        conn = get_conn()
        snapshot = readers.today.latest_snapshot(conn, preview_kind, today)
        if snapshot is not None:
            payload = snapshot["payload"]
            return {
                "mode": "preview",
                "source": "preview",
                "as_of": payload.get("generated_at") or snapshot["snapshot_at"],
                "preview": payload,
                "flips": _decision_flips(readers, conn, today),
            }
        # 未到定时快照窗口或尚无物化快照时，不在此处计算 preview；回退最近正式记录。

    official_data = _load_official(readers, strategy, today)
    return {
        "mode": "official",
        "source": "official",
        "as_of": (official_data or {}).get("created_at"),
        "preview": None,
        "flips": _decision_flips(readers, get_conn(), today),
    }


def _decision_flips(readers: Readers, conn, day: str) -> dict[str, Any] | None:
    """统计当日盘中 preview 快照的判定跳变（只读 today_snapshot，不做任何预测）。

    - `state_flips`：动作（目标状态）相邻变化次数；
    - `regime_flips`：牛熊判定相邻变化次数；
    - 快照 <2 份返回 None（无从谈起）。
    """
    series = readers.today.day_series(conn, PREVIEW_KIND, day)
    if len(series) < 2:
        return None
    state_flips = 0
    regime_flips = 0
    last_flip_at: str | None = None
    prev_state = None
    prev_regime = None
    for item in series:
        payload = item["payload"]
        state = payload.get("state")
        regime = payload.get("regime")
        if prev_state is not None and (state != prev_state or regime != prev_regime):
            if state != prev_state:
                state_flips += 1
            if regime != prev_regime:
                regime_flips += 1
            last_flip_at = item["snapshot_at"]
        prev_state, prev_regime = state, regime
    return {
        "samples": len(series),
        "state_flips": state_flips,
        "regime_flips": regime_flips,
        "last_flip_at": last_flip_at,
    }


def official(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """最新已落库全天候正式记录 section；供当前持仓与正式策略回退共用。"""
    return _official_section(readers, now, None)


def strategy(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """今日全天候策略视图元信息；preview 模式携带实时预估 payload，official 模式由 official section 提供数据。"""
    return _strategy_section(
        readers,
        now,
        strategy=None,
        preview_kind=PREVIEW_KIND,
    )


def pure_attack_official(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """最新已落库纯进攻正式记录 section；供今日页纯进攻当前持仓与正式回退共用。"""
    return _official_section(readers, now, PURE_ATTACK)


def pure_attack_strategy(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """今日纯进攻策略视图；盘中只读 pure_attack_preview 快照，否则回退正式记录。"""
    return _strategy_section(
        readers,
        now,
        strategy=PURE_ATTACK,
        preview_kind=PURE_ATTACK_PREVIEW_KIND,
    )


def pure_defense_official(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """最新已落库纯防守正式记录 section；供今日页纯防守持仓与正式回退共用。"""
    return _official_section(readers, now, PURE_DEFENSE)


def pure_defense_strategy(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """今日纯防守策略视图；盘中只读 pure_defense_preview 快照，否则回退正式记录。"""
    return _strategy_section(
        readers,
        now,
        strategy=PURE_DEFENSE,
        preview_kind=PURE_DEFENSE_PREVIEW_KIND,
    )


def attack_cash_official(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """最新已落库牛攻熊空正式记录 section。"""
    return _official_section(readers, now, ATTACK_CASH)


def attack_cash_strategy(readers: Readers, now: datetime | None = None) -> dict[str, Any]:
    """今日牛攻熊空策略视图；盘中只读 attack_cash_preview 快照，否则回退正式记录。"""
    return _strategy_section(
        readers,
        now,
        strategy=ATTACK_CASH,
        preview_kind=ATTACK_CASH_PREVIEW_KIND,
    )
