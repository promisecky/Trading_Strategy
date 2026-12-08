"""四标的"分型"择时策略(价值回归 510300/510500 + 趋势确认 159949/588000)。

独立五件套: config(规则/参数) / store(自建 quad_* 表) / sources+fetch(数据) /
engine+report+control(纯计算) / api(路由)。与现有策略模块互不复用、互不引用。
"""

from __future__ import annotations

__all__ = ["api", "audit", "config", "control", "engine", "fetch", "pb", "report", "sources", "store"]
