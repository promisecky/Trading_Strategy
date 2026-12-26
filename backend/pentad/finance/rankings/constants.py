"""排名与全天候共用的规则常量。

这个模块只允许依赖 core.contracts；不要 import 评分、防御、pandas 或数据库实现。
"""

from __future__ import annotations

from pentad.core.contracts import TREASURY_CODE

HOLD_TOP = 5
HOLD_BUFFER_RANK = 15  # 排名跌出前 15 才卖; 前 5 全换会多付约 1.1pp/年成本
REBALANCE_EVERY = 6  # S6.4.0 同状态轮动周期（交易日）
REBALANCE_OFFSET = 4  # 序号除以 6 余 4 的交易日轮动（首个节点 2015-01-09）
ENTRY_EVERY = 2  # 偶数日允许首次建仓与防御转攻
ENTRY_OFFSET = 0
CORE_ANCHOR = "2015-01-05"  # 交易日序号锚点

ATTACK_RULE_VERSION = "core8-t1-v13"
DEFENSE_RULE_VERSION = "defense-v6"

__all__ = [
    "ATTACK_RULE_VERSION",
    "CORE_ANCHOR",
    "DEFENSE_RULE_VERSION",
    "ENTRY_EVERY",
    "ENTRY_OFFSET",
    "HOLD_BUFFER_RANK",
    "HOLD_TOP",
    "REBALANCE_EVERY",
    "REBALANCE_OFFSET",
    "TREASURY_CODE",
]
