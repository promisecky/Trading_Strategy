"""ETF 公司行为/前复权事件的纯计算。

前复权价格是"从今天往过去看"的移动序列: 每次分红/折算都会改变除权日之前
的全部历史。腾讯对现金分红采用加性调整(qfq = raw - D), 对份额拆分采用乘性
调整(qfq = raw / ratio), 混合事件是两者的仿射组合:

    qfq_before_ex = factor * qfq_stored + offset

本模块只做纯函数, 不 import SQLite/FastAPI/网络; 读写由 repositories/adjustments
和 pipelines 负责。事件只作用于 date < ex_date 的行, raw/volume 永远不动。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# 价格保留 3 位小数, 容差要覆盖舍入噪声; 单日毛刺不能当成事件。
ABS_TOL = 0.002
REL_TOL = 0.0005
MIN_EVENT_MOVE = 0.001
MIN_PRE_BARS = 2
MIN_POST_BARS = 2
SPLIT_MIN_STEP = 0.15
MAX_CASH_OFFSET_RATIO = 0.15
MAX_DAILY_MOVE = 0.30


@dataclass(frozen=True)
class InferredEvent:
    ex_date: str
    factor: float
    offset: float
    kind: str
    pre_samples: int
    post_samples: int
    residual: float


def affine_fit(pairs: Sequence[tuple[float, float]]) -> tuple[float, float, float]:
    """最小二乘拟合 y = factor*x + offset, 返回 (factor, offset, 最大绝对残差)。"""
    if len(pairs) < 2:
        raise ValueError("affine_fit requires at least 2 pairs")
    xs = [float(x) for x, _ in pairs]
    ys = [float(y) for _, y in pairs]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    var_x = sum((x - mx) ** 2 for x in xs)
    # 价格完全不动时无法识别斜率; 按加性平移处理。
    factor = (
        1.0
        if var_x <= 1e-12
        else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var_x
    )
    offset = my - factor * mx
    residual = max(abs(y - (factor * x + offset)) for x, y in zip(xs, ys))
    return factor, offset, residual


def _tol(price: float) -> float:
    return max(ABS_TOL, REL_TOL * abs(price))


def transform_is_identity(factor: float, offset: float, *, atol: float = ABS_TOL) -> bool:
    return abs(factor - 1.0) <= REL_TOL and abs(offset) <= atol


def classify_event(factor: float, offset: float, ref_price: float) -> str:
    """把仿射变换归类为现金分红/拆分/混合。"""
    factor_changed = abs(factor - 1.0) > MIN_EVENT_MOVE
    offset_changed = abs(offset) > max(ABS_TOL, abs(ref_price) * MIN_EVENT_MOVE)
    if factor_changed and offset_changed:
        return "mixed"
    if factor_changed:
        return "share_split"
    if offset_changed:
        return "cash_dividend"
    return "unknown"


def _aligned_pairs(
    source_bars: Sequence[Mapping[str, Any]],
    stored_bars: Sequence[Mapping[str, Any]],
) -> list[tuple[str, float, float]]:
    source = {str(b["date"]): float(b["close"]) for b in source_bars if b.get("close") is not None}
    stored = {str(b["date"]): float(b["close"]) for b in stored_bars if b.get("close") is not None}
    return [(date, stored[date], source[date]) for date in sorted(set(source) & set(stored))]


def infer_overlap_event(
    source_bars: Sequence[Mapping[str, Any]],
    stored_bars: Sequence[Mapping[str, Any]],
    *,
    min_pre: int = MIN_PRE_BARS,
    min_post: int = MIN_POST_BARS,
) -> InferredEvent | None:
    """从"源 qfq vs 本地 qfq"的重叠窗口推断最近一次除权事件。

    源数据是最新复权基准, 本地是旧基准。最近的一段日期应完全相同(identity),
    往前一段应满足同一个仿射变换。只接受最近一次事件; 多段/样本不足/单日毛刺
    返回 None, 交给全量修复处理。
    """
    pairs = _aligned_pairs(source_bars, stored_bars)
    if len(pairs) < min_pre + min_post:
        return None
    same = [abs(src - old) <= _tol(old) for _, old, src in pairs]
    tail_start = len(pairs)
    while tail_start > 0 and same[tail_start - 1]:
        tail_start -= 1
    post = len(pairs) - tail_start
    if post == 0:
        # 当日盘后首次拿到新除权基准：本地还没有 ex_date 当天行，重叠窗口全是除权前数据；
        # 源数据最新日期晚于本地最新日期时，把第一条新日期视为 ex_date。
        source_dates = {str(b["date"])[:10] for b in source_bars if b.get("date")}
        stored_dates = {str(b["date"])[:10] for b in stored_bars if b.get("date")}
        if not stored_dates:
            return None
        newest_stored = max(stored_dates)
        new_dates = sorted(date for date in source_dates if date > newest_stored)
        if not new_dates:
            return None
        ex_date = new_dates[0]
        post_samples = len(new_dates)
        pre_pairs = [(old, src) for _, old, src in pairs]
    elif post < min_post or tail_start < min_pre:
        return None
    else:
        ex_date = pairs[tail_start][0]
        post_samples = post
        pre_pairs = [(old, src) for _, old, src in pairs[:tail_start]]
    factor, offset, residual = affine_fit(pre_pairs)
    ref_price = sum(old for old, _ in pre_pairs) / len(pre_pairs)
    if residual > max(ABS_TOL, REL_TOL * max(abs(ref_price), 1e-9)):
        return None
    if transform_is_identity(factor, offset, atol=max(ABS_TOL, 0.002 * abs(ref_price))):
        return None
    if abs(factor - 1.0) > SPLIT_MIN_STEP and abs(offset) > abs(ref_price) * MAX_CASH_OFFSET_RATIO:
        return None
    if abs(offset) > abs(ref_price) * MAX_CASH_OFFSET_RATIO and abs(factor - 1.0) > MIN_EVENT_MOVE:
        return None
    return InferredEvent(
        ex_date=ex_date,
        factor=factor,
        offset=offset,
        kind=classify_event(factor, offset, ref_price),
        pre_samples=len(pre_pairs),
        post_samples=post_samples,
        residual=residual,
    )

