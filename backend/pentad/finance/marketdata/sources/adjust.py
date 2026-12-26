"""份额跳变甄别: 用未复权(raw)与前复权(qfq)收盘之比, 区分份额折算与真实申赎。

份额折算/拆分当日 raw 价格按 1:ratio 缩小、qfq 价格保持连续, 于是 raw/qfq 出现
台阶式变化; 真实申购赎回只会改变份额, 这个比值不变。ETF 的折算在前复权价格上
完全不可见, 只能靠两个口径对照, 否则折算会被记成巨额申购(2026-07-10 半导体ETF
159582 份额 ×5.64 就是折算, 不是申购)。

阈值取 15%: 分红除权对该比值的影响在千分位, 15% 只能来自份额整倍变化。
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from pentad.finance.marketdata.sources import kline as kline_fetch

EDGE_DAYS = 12  # jump_date 前后取自对比值的自然日跨度
SPLIT_MIN_STEP = 1.15  # raw/qfq 比值台阶超过 15% 判定为折算/合并


def fetch_raw_bars(code: str, start: str, end: str) -> list[dict[str, Any]]:
    """未复权日线(腾讯 day 口径); 失败返回空列表, 由调用方按"未甄别"处理。"""
    try:
        return kline_fetch.fetch_kline(code, start_date=start, end_date=end, fq="")
    except kline_fetch.KlineBlocked as e:
        print(f"[FETCH] adjust {code} 限流: {e}")
        return []


def fetch_window(jump_dates: list[str]) -> tuple[str, str]:
    """覆盖全部跳变日前后的最小自然日窗口。"""
    first = datetime.strptime(min(jump_dates), "%Y-%m-%d") - timedelta(days=EDGE_DAYS)
    last = datetime.strptime(max(jump_dates), "%Y-%m-%d") + timedelta(days=EDGE_DAYS)
    return first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")


def _edge_bounds(jump_date: str) -> tuple[str, str]:
    return (
        (datetime.strptime(jump_date, "%Y-%m-%d") - timedelta(days=EDGE_DAYS)).strftime("%Y-%m-%d"),
        (datetime.strptime(jump_date, "%Y-%m-%d") + timedelta(days=EDGE_DAYS)).strftime("%Y-%m-%d"),
    )


def has_edge_samples(dates: Collection[str], jump_date: str) -> bool:
    """本地台账是否够判: 跳变日前后各需 2 个交易日(新上市标的上市前没有价格, 判不了)。"""
    lo, hi = _edge_bounds(jump_date)
    before = sum(1 for d in dates if lo <= d < jump_date)
    after = sum(1 for d in dates if jump_date <= d <= hi)
    return before >= 2 and after >= 2


def _adjacent_step(factors: list[tuple[str, float]], jump_date: str) -> tuple[str, float] | None:
    """跳变日相邻两笔交易的 raw/qfq 台阶。

    折算的份额行日期是登记日, 价格除权日通常是登记日当天或下一交易日; 只有**紧邻**
    跳变日的台阶才算折算。跳变日之后隔了多日的旧台阶(例如折算前几天的真实申购)
    不能算到这笔跳变头上。返回 (台阶日期, after/before); 无台阶返回 ("", 1.0);
    样本不足返回 None。
    """
    idx = next((i for i, (date, _) in enumerate(factors) if date >= jump_date), None)
    if idx is None or idx < 1 or idx + 1 >= len(factors):
        return None
    for (_, before), (date, after) in ((factors[idx - 1], factors[idx]), (factors[idx], factors[idx + 1])):
        ratio = after / before
        if ratio >= SPLIT_MIN_STEP or ratio <= 1 / SPLIT_MIN_STEP:
            return date, ratio
    return "", 1.0


def classify(raw_bars: list[dict[str, Any]], qfq: dict[str, float], jump_date: str) -> str | None:
    """返回 'split'(折算/合并) 或 'flow'(真实申赎); 样本不足返回 None 表示待重试。

    只看“跳变日前后存在台阶”会把折算次日的大额申购误判为第二次折算
    (515260 2025-09-16: 份额 +46%, 台阶已在前一日完成); 必须要求台阶紧邻跳变日。
    """
    factors = [
        (b["date"], b["close"] / qfq[b["date"]]) for b in raw_bars if b["date"] in qfq and b["close"] and qfq[b["date"]]
    ]
    step = _adjacent_step(factors, jump_date)
    if step is None:
        return None
    step_date, _ = step
    return "split" if step_date else "flow"
