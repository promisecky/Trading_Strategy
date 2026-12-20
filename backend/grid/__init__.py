"""日K网格工作台(人定区间 / 程序画线 / 后续行情检验)。

独立五件套: config(规则与参数) / store(grid_* 表) / sources(不复权日K按需抓取) /
engine(定价+整手仓位+稳健筛选+回放, 纯计算) / api(路由)。与其它策略模块互不复用。
"""

from __future__ import annotations

__all__ = ["api", "config", "engine", "sources", "store"]
