"""日度记账辅助：segment 收益与 data_note 拼接（纯函数）。"""

from __future__ import annotations

from pentad.finance.allweather.engine.models import DayFacts


def data_note(facts: DayFacts, stale_prices: bool) -> str:
    notes: list[str] = []
    if facts.macro is not None and facts.macro.carried:
        notes.append("macro_carried")
    if stale_prices:
        notes.append("prices_stale")
    return ",".join(notes)


def segment_return(nav: float, start_nav: float | None) -> float:
    if not start_nav or start_nav <= 0:
        return 0.0
    return round(nav / start_nav - 1.0, 8)
