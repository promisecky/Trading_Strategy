"""份额折算归一一致性测试：重建链路可安全重算。

覆盖三条份额消费路径对同一合成事件必须给出一致语义：
1. 宏观 `build_theme_share_growth_series`（theme_share_growth20 唯一生产者，日度与 NumPy 重建共用）；
2. 排名单日路径 `features.load_shares` → `scale.normalize`；
3. 排名 NumPy 重建路径 `inputs._load_attack_shares`。

场景：14 只行业主题 ETF 份额恒定 10 亿份、价格 1.0；SPLIT1 在第 40 日发生 ×5 折算
（10→50 亿份，纯口径变化，无真实申赎）；FLOW1 在第 45 日发生 +20% 真实申购。
断言：折算日之后的主题增长率不含口径跳变（≈0），真实申购按规模加权保留；
两条排名路径的归一序列逐元素相等；主题增长率两次重算完全一致（幂等，可重建）。
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

from pentad.finance.allweather.data.theme_flow import build_theme_share_growth_series
from pentad.finance.rankings.numpy_tasks.inputs import _load_attack_shares
from pentad.finance.rankings.scoring import features as scoring_features

SPLIT_CODE = "599001"
FLOW_CODE = "599002"
OTHER_CODES = [f"5990{i:02d}" for i in range(3, 15)]
ALL_CODES = [SPLIT_CODE, FLOW_CODE] + OTHER_CODES
SPLIT_DAY_INDEX = 40
FLOW_DAY_INDEX = 45
SPLIT_RATIO = 5.0


def _business_days(count: int) -> list[str]:
    days: list[str] = []
    current = date(2025, 1, 2)
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


@pytest.fixture()
def conn() -> sqlite3.Connection:
    """内存库：合成份额/价格/分类与一个 split、一个 flow 甄别事件。"""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(
        """
        CREATE TABLE etf_category (code TEXT PRIMARY KEY, category TEXT, industry TEXT);
        CREATE TABLE etf_shares (date TEXT, code TEXT, shares_yi REAL, PRIMARY KEY (date, code));
        CREATE TABLE etf_share_scale (date TEXT, code TEXT, ratio REAL, method TEXT);
        CREATE TABLE etf_daily (date TEXT, code TEXT, close REAL, raw_close REAL, PRIMARY KEY (date, code));
        """
    )
    days = _business_days(60)
    for code in ALL_CODES:
        c.execute("INSERT INTO etf_category VALUES (?, 'industry_theme', 'semiconductor')", (code,))
        for i, day in enumerate(days):
            shares = 10.0
            if code == SPLIT_CODE and i >= SPLIT_DAY_INDEX:
                shares = 10.0 * SPLIT_RATIO
            if code == FLOW_CODE and i >= FLOW_DAY_INDEX:
                shares = 12.0
            c.execute("INSERT INTO etf_shares VALUES (?, ?, ?)", (day, code, shares))
            c.execute("INSERT INTO etf_daily VALUES (?, ?, 1.0, 1.0)", (day, code))
    c.execute(
        "INSERT INTO etf_share_scale VALUES (?, ?, ?, 'split')",
        (days[SPLIT_DAY_INDEX], SPLIT_CODE, SPLIT_RATIO),
    )
    c.execute(
        "INSERT INTO etf_share_scale VALUES (?, ?, ?, 'flow')",
        (days[FLOW_DAY_INDEX], FLOW_CODE, 1.2),
    )
    c.commit()
    return c


def test_theme_growth_ignores_split_keeps_flow(conn: sqlite3.Connection) -> None:
    days = _business_days(60)
    growth = build_theme_share_growth_series(conn, days)

    # 折算日之后：口径跳变不得进入增长率（未归一会得到 ~+36% 的假增长）
    after_split = growth[days[SPLIT_DAY_INDEX + 1]]
    assert after_split is not None and abs(after_split) < 1e-9

    # 真实申购保留：FLOW1 +20%，14 只等权 → 规模加权总增长 = 0.2 / 14
    after_flow = growth[days[FLOW_DAY_INDEX + 1]]
    assert after_flow is not None
    assert abs(after_flow - 0.2 / 14) < 1e-9


def test_theme_growth_rebuild_is_idempotent(conn: sqlite3.Connection) -> None:
    """同一输入重算两次结果一致：重建/修复可安全重跑。"""
    days = _business_days(60)
    first = build_theme_share_growth_series(conn, days)
    second = build_theme_share_growth_series(conn, days)
    assert first == second


def test_ranking_paths_normalization_parity(conn: sqlite3.Connection) -> None:
    """排名单日路径与 NumPy 重建路径的归一份额序列必须逐元素一致。"""
    days = _business_days(60)
    start, end = days[0], days[-1]

    single = scoring_features.load_shares(conn, start, end)
    split_points = single[SPLIT_CODE]
    assert [p["shares_yi"] for p in split_points] == pytest.approx([50.0] * 60)
    assert [p["shares_raw"] for p in split_points][:SPLIT_DAY_INDEX] == pytest.approx([10.0] * SPLIT_DAY_INDEX)
    flow_points = single[FLOW_CODE]
    assert [p["shares_yi"] for p in flow_points] == pytest.approx([p["shares_raw"] for p in flow_points])

    numpy_map = _load_attack_shares(conn, {SPLIT_CODE, FLOW_CODE}, start, end)
    for code, points in ((SPLIT_CODE, split_points), (FLOW_CODE, flow_points)):
        got = numpy_map[code]
        expected = [p["shares_yi"] for p in points]
        assert list(got.normalized) == pytest.approx(expected)
        assert list(got.raw) == pytest.approx([p["shares_raw"] for p in points])
