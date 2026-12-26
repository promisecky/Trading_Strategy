"""每日排名 NumPy 任务的输入/输出数据结构。

只承载数组与派生字段，不包含数据库 I/O 或业务规则。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pentad.finance.rankings.market_split_factor import MarketSplitFactor
from pentad.finance.rankings.split_risk import SplitRiskSeries


@dataclass(frozen=True)
class CodeBars:
    """单只 ETF 的日线数组（升序，按加载区间裁剪）。"""

    calendar_index: np.ndarray  # 对应 trade_calendar 的下标
    date_keys: np.ndarray  # YYYYMMDD
    close: np.ndarray
    volume: np.ndarray
    raw_close: np.ndarray
    zero_cross_age: np.ndarray  # 日线 MACD 穿轴年龄；窗口不足/无数据为 NaN


@dataclass(frozen=True)
class CodeShares:
    """单只 ETF 的份额数组（已按拆分事件归一到最新口径）。"""

    date_keys: np.ndarray  # YYYYMMDD
    raw: np.ndarray  # 原始份额
    normalized: np.ndarray  # 按 split 事件归一后的份额
    event: np.ndarray  # 该日期是否存在已甄别的折算/申赎事件


@dataclass(frozen=True)
class AttackInputs:
    """进攻排名计算所需的共享输入（一次加载，按日切片）。"""

    calendar: tuple[str, ...]
    signal_days: tuple[str, ...]
    meta: dict[str, dict[str, Any]]
    codes: tuple[str, ...]  # 进攻候选池（A 股权益 ETF，按代码升序）
    bars: dict[str, CodeBars]
    shares: dict[str, CodeShares]
    shares_through: dict[str, str | None]
    universe: dict[str, int]
    data_through: dict[str, str]
    qfq_revision: str | None
    split_risk: SplitRiskSeries
    market_split: dict[str, MarketSplitFactor | None] = field(default_factory=dict)


@dataclass(frozen=True)
class DefenseInputs:
    """防御排名计算所需的共享面板（一次加载，按日切片）。"""

    calendar: tuple[str, ...]
    signal_days: tuple[str, ...]
    meta: dict[str, dict[str, Any]]
    code_names: dict[str, str | None]
    codes: tuple[str, ...]  # 防御候选池（按代码升序）
    panel_dates: tuple[str, ...]
    panel_close: np.ndarray  # [D, C] 前复权收盘，已 ffill
    panel_amount_raw: np.ndarray  # [D, C] 未复权成交额口径（元），已 ffill
    panel_amount_close: np.ndarray  # [D, C] 回退 qfq 收盘的成交额口径（元），已 ffill
    panel_missing_cum: np.ndarray  # [D+1, C] 窗口内 raw_close 缺失标记前缀和
    panel_window_start: np.ndarray  # [D] 自然日 260 天窗口起点行下标
    panel_returns: np.ndarray  # [D, C] 日收益
    panel_ma60: np.ndarray  # [D, C] 60 日均线
    panel_has_raw: np.ndarray  # [D, C] 当日有真实 K 线
    market_returns: np.ndarray  # [D] 沪深300 日收益，与 panel_dates 对齐
    market_has: np.ndarray  # [D] 沪深300 当日是否在收益率索引中
    universe: dict[str, int]
    data_through: dict[str, str]
    qfq_revision: str | None


@dataclass(frozen=True)
class RankingDayOutput:
    """某日某个策略的排名输出（待落库）。"""

    strategy: str
    signal_date: str
    rows: tuple[dict[str, Any], ...]
    detail: dict[str, Any]
    run: dict[str, Any]
