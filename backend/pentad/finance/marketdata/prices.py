"""成交额/AUM 的价格选择: 窗口内 all-or-none 使用 raw_close, 不逐 bar 混用 qfq。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pentad.core.config import RAW_PRICE_FALLBACK


def raw_price_series(
    bars: Sequence[Mapping[str, Any]],
    n: int,
    *,
    fallback: bool | None = None,
) -> tuple[list[float] | None, str]:
    """返回 (价格序列, basis); basis 为 raw / qfq_fallback / missing。

    只要窗口内有一根没有 raw_close, 整段都退回 qfq (或 missing), 不能逐 bar 混用。
    """
    window = list(bars)[-n:]
    if not window:
        return None, "missing"
    raw = [b.get("raw_close") for b in window]
    if all(value is not None and float(value) > 0 for value in raw):
        return [float(value) for value in raw], "raw"  # type: ignore[arg-type]
    allow = RAW_PRICE_FALLBACK if fallback is None else fallback
    if not allow:
        return None, "missing"
    closes = [b.get("close") for b in window]
    if all(value is not None and float(value) > 0 for value in closes):
        return [float(value) for value in closes], "qfq_fallback"  # type: ignore[arg-type]
    return None, "missing"


def raw_last_price(bar: Mapping[str, Any], *, fallback: bool | None = None) -> tuple[float | None, str]:
    value = bar.get("raw_close")
    if value is not None and float(value) > 0:
        return float(value), "raw"
    allow = RAW_PRICE_FALLBACK if fallback is None else fallback
    close = bar.get("close")
    if allow and close is not None and float(close) > 0:
        return float(close), "qfq_fallback"
    return None, "missing"
