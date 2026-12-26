"""全市场 ETF 份额拆分滚动事实在进攻排名中的显式消费规则（纯规则层）。

事实来源：`fact_macro_split_daily.split_etf_count_20d`（T-1 可用口径，见
`finance/macro/split_facts.py`）。本模块只把事实转成排名中的市场级风险因子：

- 市场级扣分：`min(split_etf_count_20d * 0.01, 0.10)`，只减不加；
- 该值对当日全部候选相同，因此只改变策略总分、不改变同日候选相对名次；
  它的作用是显式留痕与后续研究入口，而不是伪装成截面因子；
- 事实行缺失（旧库未回填）时返回 None，评分逻辑不扣分也不生成因子行；
- 不在本模块读数据库；数据适配在 `market_split_data.py`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SPLIT_MARKET_FACTOR_KEY = "market_split_breadth_20d"
SPLIT_MARKET_FACTOR_LABEL = "全市场20日拆分ETF"
SPLIT_MARKET_WINDOW_DAYS = 20
SPLIT_MARKET_PENALTY_PER_ETF = 0.01
SPLIT_MARKET_PENALTY_CAP = 0.10


def split_market_penalty(count: int) -> float:
    """将滚动 20 日拆分 ETF 家数映射为显式市场级扣分（封顶 0.10）。"""
    value = max(int(count), 0)
    if value <= 0:
        return 0.0
    return round(min(value * SPLIT_MARKET_PENALTY_PER_ETF, SPLIT_MARKET_PENALTY_CAP), 6)


@dataclass(frozen=True)
class MarketSplitFactor:
    """一次排名可用的预计算拆分事实快照（严格早于信号日的最近一行）。"""

    fact_date: str
    split_etf_count_20d: int
    split_event_count_20d: int = 0
    split_ratio_sum_20d: float = 0.0
    split_ratio_max_20d: float | None = None
    window_days: int = SPLIT_MARKET_WINDOW_DAYS

    @property
    def penalty(self) -> float:
        return split_market_penalty(self.split_etf_count_20d)

    def factor_row(self) -> dict[str, Any]:
        """生成排名因子明细中的显式市场级因子行。"""
        penalty = self.penalty
        contrib = round(-penalty, 6)
        if contrib == 0:
            contrib = 0.0
        return {
            "key": SPLIT_MARKET_FACTOR_KEY,
            "label": SPLIT_MARKET_FACTOR_LABEL,
            "kind": "count",
            "value": float(self.split_etf_count_20d),
            "z": None,
            "weight": None,
            "contrib": contrib,
            "note": (
                f"事实日 {self.fact_date}（T-1）：过去 {self.window_days} 个交易日全市场发生"
                f"份额拆分的 ETF {self.split_etf_count_20d} 只（事件 {self.split_event_count_20d} 次）；"
                f"市场级扣分 {penalty:.2f}（全市场同值，不改同日相对名次）"
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_date": self.fact_date,
            "window_days": self.window_days,
            "split_etf_count_20d": self.split_etf_count_20d,
            "split_event_count_20d": self.split_event_count_20d,
            "split_ratio_sum_20d": self.split_ratio_sum_20d,
            "split_ratio_max_20d": self.split_ratio_max_20d,
            "penalty": self.penalty,
        }


__all__ = [
    "MarketSplitFactor",
    "SPLIT_MARKET_FACTOR_KEY",
    "SPLIT_MARKET_FACTOR_LABEL",
    "SPLIT_MARKET_PENALTY_CAP",
    "SPLIT_MARKET_PENALTY_PER_ETF",
    "SPLIT_MARKET_WINDOW_DAYS",
    "split_market_penalty",
]
