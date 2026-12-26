"""日K聚合为周K/月K: 周按 ISO 周分组, 月按自然月分组, 标签取组内最后一个交易日。"""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

PERIODS = ("day", "week", "month")
Bar = dict[str, Any]
GroupKey = Callable[[date], tuple[int, ...]]


def _iso_week(day: date) -> tuple[int, int]:
    iso = day.isocalendar()
    return iso.year, iso.week


def _month(day: date) -> tuple[int, int]:
    return day.year, day.month


def _first(group: list[Bar], field: str) -> float | None:
    for bar in group:
        if bar.get(field) is not None:
            return float(bar[field])
    return None


def _last(group: list[Bar], field: str) -> float | None:
    for bar in reversed(group):
        if bar.get(field) is not None:
            return float(bar[field])
    return None


def _max(group: list[Bar], field: str) -> float | None:
    values = [bar[field] for bar in group if bar.get(field) is not None]
    return max(values) if values else None


def _min(group: list[Bar], field: str) -> float | None:
    values = [bar[field] for bar in group if bar.get(field) is not None]
    return min(values) if values else None


def _sum(group: list[Bar], field: str) -> float | None:
    values = [bar[field] for bar in group if bar.get(field) is not None]
    return sum(values) if values else None


def _basis(group: list[Bar]) -> str | None:
    values = {bar.get("amount_basis") for bar in group if bar.get("amount_basis")}
    if not values:
        return None
    if values == {"raw"}:
        return "raw"
    if values == {"qfq_fallback"}:
        return "qfq_fallback"
    return "mixed"


def _share_event(group: list[Bar]) -> str | None:
    """组内出现折算就标 split（份额口径变化），否则保留普通申赎标记。"""
    kinds = [bar.get("share_event") for bar in group if bar.get("share_event")]
    if "split" in kinds:
        return "split"
    return "flow" if kinds else None


def _share_ratio(group: list[Bar]) -> float | None:
    for bar in reversed(group):
        if bar.get("share_event") == "split" and bar.get("share_ratio") is not None:
            return float(bar["share_ratio"])
    for bar in reversed(group):
        if bar.get("share_ratio") is not None:
            return float(bar["share_ratio"])
    return None


def _aggregate(bars: list[Bar], key_of: GroupKey) -> list[Bar]:
    groups: list[list[Bar]] = []
    current: tuple[int, ...] | None = None
    for bar in bars:
        key = key_of(date.fromisoformat(bar["date"]))
        if key != current:
            groups.append([])
            current = key
        groups[-1].append(bar)
    return [
        {
            "date": group[-1]["date"],
            "open": _first(group, "open"),
            "close": _last(group, "close"),
            "high": _max(group, "high"),
            "low": _min(group, "low"),
            "volume": _sum(group, "volume"),
            "raw_close": _last(group, "raw_close"),
            "amount_yi": _sum(group, "amount_yi"),
            "amount_basis": _basis(group),
            "shares_yi": _last(group, "shares_yi"),
            "shares_t1_yi": _last(group, "shares_t1_yi"),
            "aum_yi": _last(group, "aum_yi"),
            "share_event": _share_event(group),
            "share_ratio": _share_ratio(group),
        }
        for group in groups
    ]


def resample(bars: list[Bar], period: str) -> list[Bar]:
    """按周期聚合; day 原样返回, 未知周期抛 ValueError。"""
    if period == "day":
        return list(bars)
    if period == "week":
        return _aggregate(bars, _iso_week)
    if period == "month":
        return _aggregate(bars, _month)
    raise ValueError(f"unsupported period: {period}")
