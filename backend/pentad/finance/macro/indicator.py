"""宏观短期赚钱效应指标：10 日均上涨 ETF 占比。"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from typing import Any

from pentad.core.contracts import UP_RATIO_MA_MIN_PERIODS, UP_RATIO_MA_WINDOW


def _ratio(row: Any) -> Any:
    try:
        return row["ret1_up_ratio"]
    except (TypeError, IndexError, KeyError):
        return row[0]


def average_up_ratios(values: list[Any]) -> float | None:
    nums = [float(value) for value in values if value is not None]
    if len(nums) < UP_RATIO_MA_MIN_PERIODS:
        return None
    return round(sum(nums) / len(nums), 6)


def build_up_ratio_ma10_map(
    rows: Iterable[tuple[str, float | None]],
) -> dict[str, float | None]:
    """按 signal_date 升序输入逐日 ret1_up_ratio，返回逐日 10 日均上涨占比。"""
    result: dict[str, float | None] = {}
    window: deque[float | None] = deque(maxlen=UP_RATIO_MA_WINDOW)
    for day, ratio in rows:
        window.append(ratio)
        result[day] = average_up_ratios(list(window))
    return result


def point_up_ratio(up: Any, down: Any, flat: Any) -> float | None:
    values = [up, down, flat]
    if not all(isinstance(value, (int, float)) for value in values):
        return None
    total = float(up) + float(down) + float(flat)
    if total <= 0:
        return None
    return round(float(up) / total, 6)


def up_ratio_ma10_for_day(conn: Any, day: str) -> float | None:
    rows = conn.execute(
        "SELECT ret1_up_ratio FROM fact_macro_daily WHERE signal_date <= ? "
        "ORDER BY signal_date DESC LIMIT ?",
        (day, UP_RATIO_MA_WINDOW),
    ).fetchall()
    values = [_ratio(row) for row in reversed(rows)]
    return average_up_ratios(values)


def prior_up_ratios(conn: Any, before_day: str) -> list[Any]:
    rows = conn.execute(
        "SELECT ret1_up_ratio FROM fact_macro_daily WHERE signal_date < ? "
        "ORDER BY signal_date DESC LIMIT ?",
        (before_day, UP_RATIO_MA_WINDOW - 1),
    ).fetchall()
    return [_ratio(row) for row in reversed(rows)]


def projected_up_ratio_ma10(conn: Any, day: str, current_ratio: float | None) -> float | None:
    if current_ratio is None:
        return None
    return average_up_ratios([*prior_up_ratios(conn, day), current_ratio])
