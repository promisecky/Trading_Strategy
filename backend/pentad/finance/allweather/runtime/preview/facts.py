"""全天候今日预估输入组装：把盘中多来源数据装配成 step_day 需要的 DayFacts。

这一层只负责“取状态 + 组事实”，不执行引擎、不写数据库：
- 上一官方 checkpoint（断点连续性检查）；
- 宏观：当日已结算事实 / 盘中 projection / 最近已结算 carried；
- 排名：类型化的盘中排名输入 → AttackDay / DefenseDay；
- 行情：已落库最近收盘 + 可选的实时行情覆盖；
- 再补充交易日历、名称、复权版本以及策略层因子（overlay_vol20 / theme_risk_multiplier / 拆分共识保护）。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping

from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.data.store import (
    PEER_STRATEGIES,
    load_checkpoint,
    load_strategy_checkpoint,
)
from pentad.finance.allweather.engine.models import (
    AttackDay,
    AttackRank,
    DayFacts,
    DefenseCandidate,
    DefenseDay,
    EngineState,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.runtime.preview.models import (
    PreviewBlocked,
    PreviewInput,
    PreviewMarketInput,
    PreviewQuote,
    PreviewRankingPayload,
    PreviewRequest,
)
from pentad.finance.marketdata_api import get_market_reader
from pentad.finance.rankings.constants import CORE_ANCHOR, TREASURY_CODE
from pentad.finance.rankings.split_consensus import SplitConsensusFlags


def build_preview_input(
    conn: sqlite3.Connection,
    request: PreviewRequest,
) -> PreviewInput | PreviewBlocked:
    """主方法：读取上一官方断点 → 组装宏观/排名/行情 → 生成 DayFacts。"""
    repository = FactsRepository(conn)
    strategy = request.strategy
    if strategy != "allweather" and strategy not in PEER_STRATEGIES:
        raise ValueError(f"unknown preview strategy: {strategy}")
    state = _load_previous_state(conn, request.day, repository, strategy)
    if isinstance(state, PreviewBlocked):
        return state

    macro, macro_source = _macro_for_snapshot(
        conn, request.day, request.market, repository
    )
    attack, attack_date = _attack_day(request.day, request.attack)
    defense, defense_date = _defense_day(request.day, request.defense)
    quotes = _quotes(
        repository,
        request.day,
        state,
        attack,
        defense,
        fetch_live=request.market.live,
        live_quotes=request.quotes,
    )
    split_codes = {holding.code for holding in state.holdings}
    split_codes.update(row.code for row in attack.ranks)
    split_codes.update(row.code for row in defense.candidates)
    split_codes.add(TREASURY_CODE)
    macro_override = (
        {"risk_condition": macro.risk_condition} if macro is not None else None
    )
    split_trigger, split_penalized_codes = repository.split_day_flags(
        request.day,
        split_codes,
        macro_override=macro_override,
    )
    consensus = repository.split_consensus_flags(request.day, split_codes)
    facts = _build_day_facts(
        repository,
        request.day,
        macro,
        attack,
        defense,
        quotes,
        split_trigger=split_trigger,
        split_penalized_codes=split_penalized_codes,
        consensus=consensus,
    )
    return PreviewInput(
        state=state,
        facts=facts,
        market=request.market,
        macro_source=macro_source,
        ranking_dates=frozenset(item for item in (attack_date, defense_date) if item),
        ranking_live=request.attack.live or request.defense.live,
        strategy=strategy,
    )


def _load_previous_state(
    conn: sqlite3.Connection,
    day: str,
    repository: FactsRepository,
    strategy: str = "allweather",
) -> EngineState | PreviewBlocked:
    """读取上一官方 checkpoint（全天候或伴生策略），并校验日期与交易日历连续。"""
    calendar = repository.calendar
    if day not in calendar:
        return PreviewBlocked("blocked_calendar_missing")

    index = calendar.index(day)
    previous_day = calendar[index - 1] if index > 0 else None
    state = (
        load_checkpoint(conn, day)
        if strategy == "allweather"
        else load_strategy_checkpoint(conn, strategy, day)
    )
    first_day = repository.first_trading_day(CORE_ANCHOR)
    if state is None:
        if day != first_day:
            return PreviewBlocked("blocked_state_missing", previous_day=previous_day)
        return initial_state(
            overlay_exposure=repository.overlay_exposure_for_day(day)
        )
    if previous_day is not None and state.date != previous_day:
        return PreviewBlocked(
            "blocked_state_missing",
            previous_day=previous_day,
            state_date=state.date,
        )
    return state


def _build_day_facts(
    repository: FactsRepository,
    day: str,
    macro: MacroDay | None,
    attack: AttackDay,
    defense: DefenseDay,
    quotes: dict[str, Quote],
    *,
    split_trigger: bool = False,
    split_penalized_codes: frozenset[str] = frozenset(),
    consensus: SplitConsensusFlags | None = None,
) -> DayFacts:
    """把各来源组装成纯引擎唯一认识的事实对象。"""
    return DayFacts(
        date=day,
        calendar=repository.calendar,
        macro=macro,
        attack=attack,
        defense=defense,
        quotes=quotes,
        names=repository.names,
        qfq_revision=repository.qfq_revision,
        overlay_vol20=repository.overlay_vol20(day),
        theme_risk_multiplier=repository.theme_risk_multiplier(day),
        split_trigger=split_trigger,
        split_penalized_codes=split_penalized_codes,
        split_consensus_active=bool(consensus.active) if consensus is not None else False,
        split_consensus_industries=consensus.industries if consensus is not None else (),
        split_consensus_affected_codes=(
            consensus.affected_codes if consensus is not None else frozenset()
        ),
        split_consensus_market_factor=(
            consensus.market_factor if consensus is not None else 1.0
        ),
        split_consensus_industry_factor=(
            consensus.industry_factor if consensus is not None else 1.0
        ),
    )


def _attack_day(
    day: str,
    payload: PreviewRankingPayload,
) -> tuple[AttackDay, str | None]:
    rows = payload.rows
    ranking_date = payload.trade_date
    if not rows:
        if payload.present:
            return AttackDay(day, "empty", (), ranking_date or day), ranking_date
        return AttackDay(day, "missing"), ranking_date
    ranks = [
        AttackRank(row.code, int(row.attack_rank), row.attack_score)
        for row in rows
        if row.attack_rank is not None
    ]
    if not ranks:
        return AttackDay(day, "empty", (), ranking_date or day), ranking_date
    ranks.sort(key=lambda row: row.rank)
    return AttackDay(day, "ok", tuple(ranks), ranking_date or day), ranking_date


def _defense_day(
    day: str,
    payload: PreviewRankingPayload,
) -> tuple[DefenseDay, str | None]:
    rows = payload.rows
    ranking_date = payload.trade_date
    if not rows:
        if payload.present:
            return DefenseDay(day, "empty", (), ranking_date or day), ranking_date
        return DefenseDay(day, "missing"), ranking_date
    candidates: list[DefenseCandidate] = []
    for row in rows:
        if not row.selected:
            continue
        vol = row.vol
        if not isinstance(vol, (int, float)) or vol <= 0:
            return DefenseDay(day, "failed", (), ranking_date or day), ranking_date
        candidates.append(
            DefenseCandidate(
                code=row.code,
                rank=row.rank,
                name=row.name,
                score=row.score,
                selected=True,
                vol=float(vol),
                theme=row.theme,
            )
        )
    return DefenseDay(day, "ok" if candidates else "empty", tuple(candidates), ranking_date or day), ranking_date


def _macro_for_snapshot(
    conn: sqlite3.Connection,
    day: str,
    market: PreviewMarketInput,
    repository: FactsRepository,
) -> tuple[MacroDay | None, str]:
    exact = conn.execute(
        "SELECT * FROM fact_macro_daily WHERE signal_date=?", (day,)
    ).fetchone()
    if exact is not None and exact["hs300_close"] is not None:
        return (
            MacroDay(
                date=day,
                risk_condition=bool(exact["risk_condition"]),
                breadth60=exact["breadth60"],
                breadth_threshold=exact["breadth_threshold"],
                up_ratio_ma10=repository.up_ratio_ma10(day),
                hs300_close=exact["hs300_close"],
                hs300_ma250=exact["hs300_ma250"],
                hs300_below_ma250=(
                    None
                    if exact["hs300_below_ma250"] is None
                    else bool(exact["hs300_below_ma250"])
                ),
            ),
            "settled",
        )

    # 只取当日及之前的最近一条，避免回放历史日期时读到未来日期的宏观事实。
    latest = conn.execute(
        "SELECT * FROM fact_macro_daily WHERE signal_date <= ? "
        "ORDER BY signal_date DESC LIMIT 1",
        (day,),
    ).fetchone()
    breadth = market.breadth60
    hs300 = market.hs300_price
    same_day = market.trade_date == day
    ma250 = latest["hs300_ma250"] if latest else None
    threshold = (latest["breadth_threshold"] if latest else None) or 0.30
    if same_day and breadth is not None and hs300 is not None and ma250 is not None:
        below = hs300 < float(ma250)
        up_ratio_ma10 = market.up_ratio_ma10
        if up_ratio_ma10 is None and latest is not None:
            up_ratio_ma10 = (
                latest["up_ratio_ma10"] if "up_ratio_ma10" in latest.keys() else None
            )
        if up_ratio_ma10 is not None:
            up_ratio_ma10 = float(up_ratio_ma10)
        return (
            MacroDay(
                date=day,
                risk_condition=bool(float(breadth) < float(threshold) and below),
                breadth60=float(breadth),
                breadth_threshold=float(threshold),
                up_ratio_ma10=up_ratio_ma10,
                hs300_close=float(hs300),
                hs300_ma250=float(ma250),
                hs300_below_ma250=below,
            ),
            "intraday_projected",
        )
    if latest is not None:
        latest_day = str(latest["signal_date"])[:10]
        return (
            MacroDay(
                date=latest_day,
                risk_condition=bool(latest["risk_condition"]),
                breadth60=latest["breadth60"],
                breadth_threshold=latest["breadth_threshold"],
                up_ratio_ma10=repository.up_ratio_ma10(latest_day),
                hs300_close=latest["hs300_close"],
                hs300_ma250=latest["hs300_ma250"],
                hs300_below_ma250=(
                    None
                    if latest["hs300_below_ma250"] is None
                    else bool(latest["hs300_below_ma250"])
                ),
                carried=True,
            ),
            "settled_carried",
        )
    return None, "missing"


def _quotes(
    repository: FactsRepository,
    day: str,
    state: EngineState,
    attack: AttackDay,
    defense: DefenseDay,
    *,
    fetch_live: bool,
    live_quotes: Mapping[str, PreviewQuote] | None = None,
) -> dict[str, Quote]:
    codes = {holding.code for holding in state.holdings}
    # 与正式事实层保持同一代码集合：split_clean 剔除前面排名后可能补到前 15 之外的候选。
    codes.update(row.code for row in attack.ranks)
    codes.update(row.code for row in defense.candidates if row.selected)
    codes.add(TREASURY_CODE)
    quotes = repository.quotes_for(day, codes)
    if live_quotes is not None:
        # 编排层传入的统一行情批次优先：同批价格同时供宏观、排名与 preview 使用，
        # 不再在这里二次请求实时行情。
        for code, item in live_quotes.items():
            if str(code) not in codes:
                continue
            stamp = item.time or ""
            if stamp.startswith(day) and item.price > 0:
                quotes[str(code)] = Quote(
                    str(code),
                    float(item.price),
                    day,
                    False,
                    prev_close=item.prev_close,
                )
        return quotes
    if not fetch_live:
        return quotes
    try:
        live = get_market_reader().quotes(sorted(codes), timeout=5.0)
    except Exception:  # noqa: BLE001 - 实时行情失败时退回最近收盘
        live = {}
    for code, item in (live or {}).items():
        stamp = str((item or {}).get("time") or "")
        price = (item or {}).get("price")
        prev_close = (item or {}).get("prev_close")
        if (
            stamp.startswith(day)
            and price is not None
            and float(price) > 0
        ):
            quotes[str(code)] = Quote(
                str(code),
                float(price),
                day,
                False,
                prev_close=(
                    float(prev_close)
                    if isinstance(prev_close, (int, float))
                    and not isinstance(prev_close, bool)
                    and float(prev_close) > 0
                    else None
                ),
            )
    return quotes
