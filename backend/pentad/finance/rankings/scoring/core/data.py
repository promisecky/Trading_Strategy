"""进攻策略的取数与单日评分: 加载截至信号日的行情/份额/基准, 复用 score 的纯函数打分。

拆在这里是因为回填要"一次加载、逐节点切片"(每个节点都重读全库会慢一个数量级),
排名构建共用同一份切片口径, 避免两套 logic 打分。
时点纪律: 只读 ≤ 信号日的行; load_end 只放大"能读到哪天", 切片仍按信号日截断。
"""

from __future__ import annotations

import math
import sqlite3
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from typing import Any

from pentad.finance.marketdata.kline import states as macd_states
from pentad.finance.rankings.market_split_factor import MarketSplitFactor
from pentad.finance.rankings.scoring import features
from pentad.finance.rankings.scoring.core import rebalance
from pentad.finance.rankings.scoring.core import score as core
from pentad.finance.rankings.scoring.descriptors import cross_section, slices
from pentad.finance.rankings.split_risk import DaySplitRisk


def _upsert_bar(bars: list[dict[str, Any]], bar: dict[str, Any]) -> None:
    """把盘中合成的今日 bar 覆盖/追加到历史序列；不改已有历史。"""
    if not bars:
        return
    if bars[-1]["date"] == bar["date"]:
        bars[-1] = {**bars[-1], **bar}
    elif bars[-1]["date"] < bar["date"]:
        bars.append(dict(bar))


def load_context(
    conn: sqlite3.Connection,
    signal: str,
    load_end: str | None = None,
    today_bars: dict[str, dict[str, Any]] | None = None,
    today_index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """加载 [信号日-270 交易日, load_end]; 份额窗口取 120 日以保证 60 点切片是满的。

    today_bars/today_index 用于盘中排名：把实时行情合成今日 bar 覆盖到历史序列上；
    正式链路不传这两个参数。
    """
    calendar = features.trading_days(conn)
    idx = bisect_left(calendar, signal)
    if idx >= len(calendar) or calendar[idx] != signal:
        raise ValueError(f"{signal} 不是交易日")
    end = load_end or signal
    data_start = calendar[max(0, idx - features.HISTORY_DAYS)]
    shares_start = calendar[max(0, idx - slices.SHARES_SLICE_DAYS * 2)]
    meta = features.load_meta(conn)
    scope = features.equity_a_share_codes(meta)
    daily_all = {c: b for c, b in features.load_daily(conn, data_start, end).items() if c in scope}
    shares_all = {c: s for c, s in features.load_shares(conn, shares_start, end).items() if c in scope}
    indices = features.load_index(conn, data_start, end)
    if today_bars:
        for code, bar in today_bars.items():
            _upsert_bar(daily_all.get(code, []), bar)
    if today_index:
        bench = indices.setdefault(cross_section.HS300_CODE, [])
        _upsert_bar(bench, today_index)
    return {
        "meta": meta,
        "daily_all": daily_all,
        "daily_dates": {c: [bar["date"] for bar in bars] for c, bars in daily_all.items()},
        "shares_all": shares_all,
        "shares_dates": {c: [pt["date"] for pt in pts] for c, pts in shares_all.items()},
        "shares_through": max((pts[-1]["date"] for pts in shares_all.values() if pts), default=None),
        "bench": indices.get(cross_section.HS300_CODE, []),
        # core 只用日线穿轴年龄；从窗口起点加载日线，避免为一次评分载入全部历史三周期。
        # 盘中 MACD 仍以昨收为最后一点，属于可接受的估算延迟。
        "provider": macd_states.MacdStateProvider.load(
            conn, end, start=data_start, periods=("day",)
        ),
    }


def score_signal(
    ctx: dict[str, Any],
    signal: str,
    min_aum: float = features.DEFAULT_MIN_AUM_YI,
    shares_before: bool = False,
    exclude: set[str] | None = None,
    min_amount_yi: float | None = None,
    relative_liquidity: bool = True,
    *,
    industries_by_code: Mapping[str, str] | None = None,
    boards_by_code: Mapping[str, str] | None = None,
    exposures_by_code: Mapping[str, Mapping[str, float]] | None = None,
    split_risk: DaySplitRisk | None = None,
    market_split: MarketSplitFactor | None = None,
) -> list[dict[str, Any]]:
    """切片 → 特征 → 候选池 → 进攻策略评分, 返回按分降序的行(含 core_rank)。

    shares_before=True 只用严格早于信号日的份额 = 正式策略分口径
    (当日份额 T+1 才发布), 周四下午即可用这份排名做买卖决定。
    relative_liquidity=True 用当日候选池成交额中位数（core 正式口径）；
    False 时按 min_amount_yi 过滤，回填卖出明细传 None 以保留已跌破门槛的旧持仓。
    industries_by_code / boards_by_code / exposures_by_code 与 split_risk 传入当日生效的
    行业暴露与宽基联动降权；缺省不扣分。market_split 为预计算拆分事实的 T-1 最近行，
    缺省不扣市场级分。
    """
    daily, shares = slices.slice_universe(
        ctx["daily_all"],
        ctx["daily_dates"],
        ctx["shares_all"],
        ctx["shares_dates"],
        signal,
        features.HISTORY_DAYS,
        shares_before=shares_before,
    )
    bench = ctx["bench"]
    b_idx = bisect_right([b["date"] for b in bench], signal)
    bench_map = {b["date"]: b["close"] for b in bench[max(0, b_idx - features.HISTORY_DAYS) : b_idx]}
    rows = features.build_features(signal, ctx["meta"], daily, shares, bench_map)
    if relative_liquidity:
        candidates = features.select_core_candidates(rows, min_aum)
    else:
        candidates = features.select_candidates(rows, min_aum, min_amount_yi)
    if exclude:
        candidates = [row for row in candidates if row["code"] not in exclude]
    return core.score_rows(
        candidates,
        daily,
        shares,
        ctx["provider"],
        signal,
        industries_by_code=dict(industries_by_code or {}),
        boards_by_code=dict(boards_by_code or {}),
        exposures_by_code=(
            {str(code): dict(weights) for code, weights in exposures_by_code.items()}
            if exposures_by_code is not None
            else None
        ),
        split_risk=split_risk,
        market_split=market_split,
    )


def item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": row["code"],
        "name": row.get("name"),
        "core_rank": row["core_rank"],
        "core_score": row["core_score"],
        "features": {k: (None if not math.isfinite(v) else round(v, 4)) for k, v in row["core_features"].items()},
    }


def build(
    conn: sqlite3.Connection,
    signal: str,
    held: list[str],
    min_aum: float = features.DEFAULT_MIN_AUM_YI,
) -> dict[str, Any]:
    """单日评分与目标持仓; 非换仓日保持 held 不变(held 为空时按首次建仓处理)。"""
    scored = score_signal(load_context(conn, signal), signal, min_aum)
    calendar = features.trading_days(conn)
    ranked = [row["code"] for row in scored]
    on_rebalance = rebalance.should_rebalance(calendar, signal)
    target = rebalance.rebalance(held, ranked) if (on_rebalance or not held) else list(held)
    details = {row["code"]: row for row in scored}
    return {
        "signal_date": signal,
        "rebalance": on_rebalance,
        "next_rebalance": rebalance.next_rebalance(calendar, signal),
        "scored": len(scored),
        "min_aum_yi": min_aum,
        "holdings": target,
        "holding_details": [item(details[c]) for c in target if c in details],
        "ranked": [item(row) for row in scored[:20]],
    }
