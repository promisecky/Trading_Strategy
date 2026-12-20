from __future__ import annotations

from mabuy import engine
from mabuy.config import (
    CASH_RATE,
)


def _params(
    ma: int,
    exit_rule: str,
    target: float,
    stop: float | None,
    trail: float | None,
    hold: int | None,
    exit_ma: int | None,
    cost: float,
    signal: str,
    buffer_pct: float,
    entry_timing: str,
    exit_timing: str,
    start: str | None,
    end: str | None,
) -> engine.Params:
    return engine.Params(
        ma=ma,
        exit_rule=exit_rule,
        target_pct=target,
        hard_stop_pct=stop,
        trail_pct=trail,
        max_hold=hold,
        exit_ma=exit_ma or ma,
        cost=cost,
        cash_rate=CASH_RATE,
        signal=signal,
        entry_buffer_pct=buffer_pct,
        entry_timing=entry_timing,
        exit_timing=exit_timing,
        start=start or None,
        end=end or None,
    )
