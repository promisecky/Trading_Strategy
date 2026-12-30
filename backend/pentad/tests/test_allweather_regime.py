"""牛熊判定政策：滞回（全天候）与裸危险象限（牛攻熊空）是同一宏观事实的两种解释。"""

from __future__ import annotations

import sqlite3

from pentad.composition import ensure_schemas
from pentad.finance.allweather.data.facts import FactsRepository
from pentad.finance.allweather.engine.models import ATTACK, BEAR, BULL, DEFENSE, MacroDay
from pentad.finance.allweather.engine.regime import hysteresis_regime, raw_danger_regime
from pentad.finance.allweather.runtime.preview import PreviewMarketInput
from pentad.finance.allweather.runtime.preview.facts import _macro_for_snapshot


def _macro(*, risk: bool, up10: float | None) -> MacroDay:
    return MacroDay(date="2026-01-05", risk_condition=risk, up_ratio_ma10=up10)


def test_regime_bear_requires_danger_and_not_panic_exhausted() -> None:
    assert hysteresis_regime(None) is None
    assert hysteresis_regime(_macro(risk=False, up10=0.20)) == BULL
    assert hysteresis_regime(_macro(risk=True, up10=0.36)) == BEAR
    # 进攻/现金转入防御：<=35% 视为极端恐慌出清，不新开防御。
    assert hysteresis_regime(_macro(risk=True, up10=0.35), ATTACK) == BULL
    assert hysteresis_regime(_macro(risk=True, up10=0.33), ATTACK) == BULL
    # 已在防御：滞回阈值 30%，33% 仍为熊市，避免边界来回切换。
    assert hysteresis_regime(_macro(risk=True, up10=0.33), DEFENSE) == BEAR
    assert hysteresis_regime(_macro(risk=True, up10=0.30), DEFENSE) == BULL
    # 缺少过滤器字段时保持原风险条件口径。
    assert hysteresis_regime(_macro(risk=True, up10=None)) == BEAR


def test_raw_danger_regime_has_no_panic_exhaustion_exemption() -> None:
    """牛攻熊空口径：危险象限内无论情绪多低都判熊（2018-10-18 灰区场景）。"""
    assert raw_danger_regime(None) is None
    assert raw_danger_regime(_macro(risk=False, up10=0.20)) == BULL
    # 同一宏观事实（危险象限 + up10=32.6%），滞回政策按持仓分 35/30，
    # 裸象限政策一律判熊——滞回属于策略层，不写入宏观事实。
    gray = _macro(risk=True, up10=0.326)
    assert hysteresis_regime(gray, ATTACK) == BULL
    assert hysteresis_regime(gray, DEFENSE) == BEAR
    assert raw_danger_regime(gray, ATTACK) == BEAR
    assert raw_danger_regime(gray, DEFENSE) == BEAR
    # 深恐慌（<=30%）在两种政策下含义相反：出清豁免 vs 依旧判熊。
    deep = _macro(risk=True, up10=0.224)
    assert hysteresis_regime(deep, DEFENSE) == BULL
    assert raw_danger_regime(deep) == BEAR
    # 缺 up10 与裸象限天然一致。
    assert raw_danger_regime(_macro(risk=True, up10=None)) == BEAR


def test_facts_repository_reads_up_ratio_ma10_from_macro_rows() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    values = [
        ("2026-01-05", 0.40, 0.50),
        ("2026-01-10", 0.45, 0.37),
        ("2026-01-11", 0.50, 0.38),
    ]
    with conn:
        conn.executemany(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_below_ma250, breadth_threshold, risk_condition, "
            " ret1_up_ratio, up_ratio_ma10) VALUES (?, 1, 0.3, 1, ?, ?)",
            values,
        )
    repo = FactsRepository(conn)
    assert repo.up_ratio_ma10("2026-01-04") is None
    assert repo.up_ratio_ma10("2026-01-05") == 0.50
    assert repo.up_ratio_ma10("2026-01-10") == 0.37
    assert repo.up_ratio_ma10("2026-01-11") == 0.38
    macro = repo._macro("2026-01-11")
    assert macro is not None and macro.up_ratio_ma10 == 0.38
    conn.close()


def test_preview_macro_uses_intraday_snapshot_up_ratio_ma10() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    dates = [f"2026-01-{index + 1:02d}" for index in range(9)]
    with conn:
        conn.executemany(
            "INSERT INTO fact_macro_daily "
            "(signal_date, hs300_close, hs300_ma250, hs300_below_ma250, breadth60, "
            " breadth_threshold, risk_condition, ret1_up_ratio, up_ratio_ma10) "
            "VALUES (?, 3900, 4000, 1, 0.2, 0.3, 1, 0.30, 0.30)",
            [(day,) for day in dates],
        )
    repo = FactsRepository(conn)
    market = {
        "trade_date": "2026-01-10",
        "live": True,
        "breadth60": 0.2,
        "hs300": {"price": 3900.0},
        "up": 2,
        "down": 8,
        "flat": 0,
        "up_ratio_ma10": 0.29,
    }
    macro, source = _macro_for_snapshot(
        conn, "2026-01-10", PreviewMarketInput.from_payload(market), repo
    )
    assert source == "intraday_projected"
    assert macro is not None
    assert macro.risk_condition is True
    assert macro.up_ratio_ma10 == 0.29
    assert hysteresis_regime(macro) == BULL
    conn.close()
