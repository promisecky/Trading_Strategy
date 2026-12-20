"""财报可见性、跨 ETF 组合输入和少数事件样本的对抗性检查。"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta

import pytest

from portfolio.analysis.focus.breadth import INDEX, study_events, supplement, triggers
from portfolio.analysis.focus.ownership import FUNDS, check_total, exposure, latest, weights
from portfolio.analysis.focus.profiles import NATIVE, Asset, Feature
from portfolio.analysis.focus.refine import BUY, INCOME, SELL, SMALL, TECH
from portfolio.analysis.focus.structure import Assets, aligned, alternatives, limit_order

DAYS = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(70)]


def _data() -> Assets:
    bars = {d: {"date": d, "open": 1.0, "close": 1.0, "low": 1.0, "high": 1.0, "volume": 100} for d in DAYS}
    features = {d: Feature(1.0, 10000, 0) for d in DAYS}
    return {c: Asset(c, deepcopy(bars), features.copy(), {NATIVE: {}}) for c in FUNDS}


def _report() -> dict:
    return {
        "code": TECH,
        "total": 100000000,
        "period": "2023-12-31",
        "published": DAYS[2],
        "top": [[str(600000 + i), "", 1000 - i] for i in range(10)],
        "sectors": {"B": 0, "C": 8000, "J": 0},
    }


def test_published_date_is_not_yet_usable_and_late_old_report_cannot_override() -> None:
    report = _report()
    older = dict(report, period="2023-09-30", published=DAYS[5])
    assert latest([report], DAYS[2]) is None
    assert latest([report, older], DAYS[6]) == report
    data = _data()
    capped = limit_order(data[TECH], [report], 0.02)
    assert capped.features[DAYS[2]].weight == 1
    assert capped.features[DAYS[3]].weight == pytest.approx(2 / 3)
    assert data[TECH].features[DAYS[3]].weight == 1
    assert limit_order(data[SMALL], [report], 0.02).features == data[SMALL].features


def test_duplicate_and_placeholder_rows_are_not_summed() -> None:
    rows = [["600011", "a", 100], ["600011", "b", None], ["600022", "c", 0]]
    assert weights(rows) == {"600011": 100, "600022": 0}
    with pytest.raises(ValueError):
        weights(rows + [rows[0]])
    for bad in (-1, float("nan"), 10001, True):
        with pytest.raises(ValueError):
            weights([["600011", "a", bad]])


def test_quarter_holiday_rounding_boundary_no_future_share() -> None:
    bars = [{"date": "2023-12-29", "shares": 1}, {"date": "2024-01-02", "shares": 2}]
    report = _report()
    assert check_total(report, bars)["date"] == "2023-12-29"
    assert check_total(dict(report, total=100000099), bars)["gap"] == 99
    for bad in [dict(report, total=100000100), dict(report, published="2023-12-31"), dict(report, total=float("nan"))]:
        with pytest.raises(ValueError):
            check_total(bad, bars)
    with pytest.raises(ValueError):
        check_total(report, bars[1:])


def test_same_name_and_missing_coverage() -> None:
    assets = _data()
    book = {"dates": [DAYS[2], DAYS[3]], "ledger": [{"units": {TECH: 100, SMALL: 200}, "value": 500}] * 2}
    report = _report()
    result = exposure(book, {c: a.bars for c, a in assets.items()}, [report, dict(report, code=SMALL)])
    assert result["missing_days"] == 1
    assert result["max"] == pytest.approx(0.06)
    assert result["stock"] == "600000"


def test_halt_excludes_both_intervals() -> None:
    assets = _data()
    del assets[SMALL].bars[DAYS[2]]
    assert list(aligned(assets, DAYS[:5])) == [DAYS[1], DAYS[4]]


def test_control_size_does_not_replace_filtered_buys() -> None:
    assets = _data()
    assets[SMALL].events[NATIVE] = {DAYS[1]: BUY, DAYS[10]: SELL}
    assets[TECH].events[NATIVE] = {DAYS[2]: BUY, DAYS[12]: SELL, DAYS[40]: BUY, DAYS[49]: SELL}
    pool = alternatives(assets, DAYS, [], DAYS[0])
    assert pool["tech20"][TECH].events == pool["dynamic"][TECH].events
    assert DAYS[40] not in pool["tech20"][TECH].events[NATIVE]
    assert DAYS[40] in assets[TECH].events[NATIVE]


def test_event_does_not_override_primary_exit_or_postpone_expiry() -> None:
    assets = _data()
    primary = {DAYS[8]: BUY, DAYS[31]: SELL}
    assets[SMALL].events[NATIVE] = primary.copy()
    days = {DAYS[1], DAYS[4], DAYS[31]}
    result = supplement(assets, assets, DAYS, days)
    assert result[SMALL].events[NATIVE] == {DAYS[1]: BUY, **primary}
    assert assets[SMALL].events[NATIVE] == primary
    assert result[TECH].events[NATIVE] == {DAYS[1]: BUY, DAYS[21]: SELL, DAYS[31]: BUY, DAYS[51]: SELL}
    assert result[TECH].features[DAYS[1]].weight == pytest.approx(2 / 3)


def test_event_forward_horizon_never_counts_incomplete_or_overlapping_windows() -> None:
    assets = _data()
    row = {SMALL: -0.04, TECH: -0.04, INCOME: -0.01, INDEX: 0.01}
    changes = {DAYS[i]: row for i in (1, 2, 21, 60)}
    assert triggers(changes, 0.04) == set(changes)
    assert not triggers(changes, 0.04, INDEX)
    for c in (TECH, SMALL):
        assets[c].bars[DAYS[22]].update(high=1.1, open=1.1)
    result = study_events(assets, DAYS, changes, 0.04)
    assert result["rows"][0]["gain"] == pytest.approx(0.1)
    assert result["rows"][-1]["gain"] is None
    assert result["stats"][INCOME + "_spaced"]["hit"]["n"] == 2
    assert result["stats"][INCOME + "_all"]["hit"]["n"] == 3
