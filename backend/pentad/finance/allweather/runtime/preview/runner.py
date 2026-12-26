"""全天候/伴生策略今日预估主流程：类型化请求 → step → 强类型结果；只读不落库。

`build_today_preview` 是 preview 子包的主方法：
1. `facts.build_preview_input`：按 `request.strategy` 读取上一断点并组装 `DayFacts`；
2. `step_day`（全天候）或 `step_peer_day`（伴生策略：纯进攻/纯防守/牛攻熊空）；
3. `payload.build_preview_payload`：把 `DayResult` 加工成 `PreviewResult`。
"""

from __future__ import annotations

import sqlite3

from pentad.finance.allweather.engine.step import step_day
from pentad.finance.allweather.runtime.peers import step_peer_day
from pentad.finance.allweather.runtime.preview.facts import (
    PreviewBlocked,
    build_preview_input,
)
from pentad.finance.allweather.runtime.preview.models import PreviewRequest, PreviewResult
from pentad.finance.allweather.runtime.preview.payload import (
    blocked_result,
    build_preview_payload,
)


def build_today_preview(
    conn: sqlite3.Connection,
    request: PreviewRequest,
) -> PreviewResult:
    """主方法：按策略组装输入 → step → 输出强类型预估结果；只读不写官方表。

    ``request.strategy`` 默认 allweather；设为 pure_attack/pure_defense/attack_cash 时读取
    ``strategy_*`` 断点并复用 ``step_peer_day``（强制/实际宏观、展示实际宏观）。
    断点缺失/不连续时返回 blocked_* 结果，不抛异常。
    """
    prepared = build_preview_input(conn, request)
    if isinstance(prepared, PreviewBlocked):
        return blocked_result(
            prepared.reason,
            request.day,
            previous_day=prepared.previous_day,
            state_date=prepared.state_date,
        )
    if prepared.strategy == "allweather":
        result = step_day(prepared.state, prepared.facts)
    else:
        result, _next_state = step_peer_day(
            prepared.state,
            prepared.facts,
            prepared.strategy,
        )
    return build_preview_payload(conn, prepared, result)
