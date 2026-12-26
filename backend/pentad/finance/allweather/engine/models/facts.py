"""引擎输入事实：一个交易日 D 的行情、宏观与排名快照。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Quote:
    """某只 ETF 在计算日的收盘快照；price_date < date 时 stale=True。

    prev_close 是除权日已按前复权口径调整的昨收；有值时优先作为当日收益基准，
    避免现金分红/拆分日沿用旧 checkpoint 收盘价造成虚假跌幅。
    """

    code: str
    close: float | None
    price_date: str | None
    stale: bool
    prev_close: float | None = None


@dataclass(frozen=True)
class MacroDay:
    """fact_macro_daily 的引擎视图。carried=True 表示当日缺失、沿用最近确认值。"""

    date: str
    risk_condition: bool
    breadth60: float | None = None
    breadth_threshold: float | None = None
    up_ratio_ma10: float | None = None
    hs300_close: float | None = None
    hs300_ma250: float | None = None
    hs300_below_ma250: bool | None = None
    carried: bool = False


@dataclass(frozen=True)
class AttackRank:
    code: str
    rank: int
    score: float | None = None


@dataclass(frozen=True)
class AttackDay:
    """当日进攻排名事实。status: ok / empty / missing / failed。"""

    date: str
    status: str
    ranks: tuple[AttackRank, ...] = ()
    data_through: str | None = None


@dataclass(frozen=True)
class DefenseCandidate:
    """防御排名明细中的一行；selected 是最终入选 top3 的标记。"""

    code: str
    rank: int | None
    name: str | None
    score: float | None
    selected: bool
    vol: float | None = None
    theme: str | None = None


@dataclass(frozen=True)
class DefenseDay:
    """当日防御排名事实。status: ok / empty / missing / failed。"""

    date: str
    status: str
    candidates: tuple[DefenseCandidate, ...] = ()
    data_through: str | None = None


@dataclass(frozen=True)
class DayFacts:
    """一个交易日 D 的全部输入事实；engine 不再访问数据库。"""

    date: str  # 当前计算交易日 D（YYYY-MM-DD）
    calendar: tuple[str, ...]  # 升序完整交易日历；用于固定节点判断与换仓间隔计算
    macro: MacroDay | None  # 当日宏观事实视图；None 表示缺失，carried=True 表示沿用最近已确认值
    attack: AttackDay | None  # 当日进攻排名事实（状态/排名/分数）；None 视为排名缺失
    defense: DefenseDay | None  # 当日防御排名事实（候选/入选标记/波动率）；None 视为排名缺失
    quotes: Mapping[str, Quote]  # 代码→收盘行情；覆盖持仓、排名候选与国债，缺失时用最近收盘并标记 stale
    names: Mapping[str, str | None]  # 代码→ETF 名称；用于换仓、成交与分析展示
    qfq_revision: str | None = None  # 行情/排名所依据的前复权版本；写入日度结果供一致性校验
    overlay_vol20: float | None = None  # D 日沪深300 20日年化波动率；用于更新次日暴露路径，缺失按默认 1.0
    theme_risk_multiplier: float = 1.0  # 行业/主题份额过热结构乘数（0~1，策略层产物）；固定节点进攻缩放，缺省 1.0
    split_trigger: bool = False  # D 是否为有效拆分事件的 T+1（仅当日检查一次持仓命中）
    split_penalized_codes: frozenset[str] = frozenset()  # D 命中行业/小宽基拆分惩罚的代码集合
    split_consensus_active: bool = False  # D 是否处于 L2 多经理拆分共识保护窗口
    split_consensus_industries: tuple[str, ...] = ()  # D 触发共识保护的行业列表
    split_consensus_affected_codes: frozenset[str] = frozenset()  # D 命中活跃行业暴露的目标代码
    split_consensus_market_factor: float = 1.0  # 整体腿乘数：活跃时 0.80
    split_consensus_industry_factor: float = 1.0  # 行业腿乘数：命中行业时 0.75
