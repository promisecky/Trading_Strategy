"""全天候历史结果版本：历史重写递增，最新日追加/修订不递增。"""

from __future__ import annotations

import sqlite3
from dataclasses import replace

from pentad.composition import ensure_schemas
from pentad.finance.allweather.data.store import (
    delete_range,
    history_revision,
    save_day,
)
from pentad.finance.allweather.engine.models import (
    AttackDay,
    AttackRank,
    DayFacts,
    MacroDay,
    Quote,
    initial_state,
)
from pentad.finance.allweather.engine.step import step_day


def test_allweather_history_revision_tracks_historical_rewrites() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    initial_rev = history_revision(conn)
    assert initial_rev is not None

    calendar = ("2026-01-05", "2026-01-06")
    ranks = tuple(AttackRank(f"C{i}", i) for i in range(1, 6))
    quotes1 = {row.code: Quote(row.code, 1.0, "2026-01-05", False) for row in ranks}
    facts1 = DayFacts(
        date="2026-01-05",
        calendar=calendar,
        macro=MacroDay(date="2026-01-05", risk_condition=False),
        attack=AttackDay("2026-01-05", "ok", ranks, "2026-01-05"),
        defense=None,
        quotes=quotes1,
        names={},
        overlay_vol20=0.10,
    )
    result1 = step_day(initial_state(), facts1)
    save_day(conn, result1, "allweather-v6")
    rev_after_first = history_revision(conn)
    assert rev_after_first == initial_rev

    quotes2 = {row.code: Quote(row.code, 1.1, "2026-01-06", False) for row in ranks}
    facts2 = replace(
        facts1,
        date="2026-01-06",
        macro=MacroDay(date="2026-01-06", risk_condition=False),
        attack=AttackDay("2026-01-06", "ok", ranks, "2026-01-06"),
        quotes=quotes2,
    )
    result2 = step_day(result1.state_after, facts2)
    save_day(conn, result2, "allweather-v6")
    rev_after_append = history_revision(conn)
    assert rev_after_append == rev_after_first

    # 修订最新交易日属于增量刷新范围，不触发历史版本递增。
    save_day(conn, replace(result2, nav=result2.nav + 0.01), "allweather-v6")
    assert history_revision(conn) == rev_after_append

    # 改写历史交易日：递增；重复写入相同历史值不再递增。
    changed_history = replace(result1, nav=result1.nav + 0.01)
    save_day(conn, changed_history, "allweather-v6")
    rev_after_history = history_revision(conn)
    assert rev_after_history != rev_after_append
    save_day(conn, changed_history, "allweather-v6")
    assert history_revision(conn) == rev_after_history

    # reset 重建先删历史区间，也必须让缓存失效。
    delete_range(conn, "2026-01-05", "2026-01-05")
    assert history_revision(conn) != rev_after_history
    conn.close()
