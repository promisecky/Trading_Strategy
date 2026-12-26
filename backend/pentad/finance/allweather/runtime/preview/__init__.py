"""全天候今日预估子包：类型化请求/结果、事实组装、输出组装与主流程。

目录结构：
- models.py：冻结 dataclass（PreviewRequest / PreviewResult 等）与 JSON 边界转换；
- facts.py：读取上一 checkpoint，把宏观/排名/行情组装成 DayFacts；
- payload.py：把 DayResult 加工成 PreviewResult；
- runner.py：主方法 build_today_preview，按顺序编排以上步骤。
"""

from __future__ import annotations

from pentad.finance.allweather.runtime.preview.facts import (
    _macro_for_snapshot as _macro_for_snapshot,
)
from pentad.finance.allweather.runtime.preview.models import (
    PreviewBlocked,
    PreviewInput,
    PreviewMarketInput,
    PreviewPnlRow,
    PreviewPosition,
    PreviewQuote,
    PreviewRankingPayload,
    PreviewRankingRow,
    PreviewRequest,
    PreviewResult,
    PreviewSkipped,
    PreviewTrade,
    PreviewWarning,
)
from pentad.finance.allweather.runtime.preview.runner import build_today_preview

# `_macro_for_snapshot` 仅为兼容旧测试/内部引用保留；新代码请从 preview.facts 导入。
__all__ = [
    "PreviewBlocked",
    "PreviewInput",
    "PreviewMarketInput",
    "PreviewPnlRow",
    "PreviewPosition",
    "PreviewQuote",
    "PreviewRankingPayload",
    "PreviewRankingRow",
    "PreviewRequest",
    "PreviewResult",
    "PreviewSkipped",
    "PreviewTrade",
    "PreviewWarning",
    "_macro_for_snapshot",
    "build_today_preview",
]
