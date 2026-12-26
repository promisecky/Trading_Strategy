"""数据字典后端的冒烟测试：建表、日历、防御权重。"""

from __future__ import annotations

from pentad.composition import ensure_schemas
from pentad.core.contracts import TREASURY_CODE
from pentad.core.db import get_conn
from pentad.finance.calendar.api import get_api as get_calendar_api
from pentad.finance.rankings.targets import target_from_ranking


def test_schemas_and_calendar_queries() -> None:
    ensure_schemas()
    conn = get_conn()
    with conn:
        conn.execute("INSERT INTO trade_calendar (date) VALUES ('2026-12-11')")
    assert get_calendar_api().is_trading_day("2026-12-11")
    assert get_calendar_api().previous_trading_day("2026-12-12") == "2026-12-11"


def test_allweather_target_from_ranking() -> None:
    weights = target_from_ranking(
        [
            {"code": "A", "selected": True, "vol": 0.10},
            {"code": "B", "selected": True, "vol": 0.12},
            {"code": "C", "selected": True, "vol": 0.14},
        ]
    )
    assert set(weights) == {"A", "B", "C", TREASURY_CODE}
    assert abs(sum(weights.values()) - 1.0) < 1e-6
