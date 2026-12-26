"""行业过热后的多经理拆分共识规则（allweather-v8 策略层输入）。

机制：行业累计涨幅进入高温区间后，若滚动 60 个交易日内该行业有至少 3 只 ETF、
至少 2 家基金公司发生份额拆分（``method='split' AND ratio>1``），视为供给方在高位
形成共识；首次触发后 20 个交易日内对进攻目标施加两层温和保护：

- 行业腿：目标组合中对该行业暴露达到 0.30 的 ETF 权重乘 ``0.75``；
- 整体腿：全部进攻目标权重乘 ``0.80``。

本模块只放纯规则、阈值与数据结构，不读写数据库；数据库适配在
``split_consensus_data.py``。规则为 2026-12-20 冻结的 allweather-v8 口径，
参数不应根据回测继续微调。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

SPLIT_CONSENSUS_WINDOW = 60  # 拆分事件回看窗口（交易日）
SPLIT_CONSENSUS_MIN_ETFS = 3  # 窗口内至少 3 只 ETF 拆分
SPLIT_CONSENSUS_MIN_MANAGERS = 2  # 窗口内至少 2 家基金公司
SPLIT_CONSENSUS_ACTIVE_DAYS = 20  # 首次触发后保护窗口（交易日）
SPLIT_CONSENSUS_EPISODE_GAP = 20  # 信号间隔不超过 20 日合并为同一 episode

SPLIT_CONSENSUS_HOT_R60 = 0.15  # 行业等权指数 60 日涨幅过热阈值
SPLIT_CONSENSUS_HOT_R120 = 0.25  # 行业等权指数 120 日涨幅过热阈值
SPLIT_CONSENSUS_MIN_ACTIVE_ETFS = 3  # 行业活跃 ETF 数下限
SPLIT_CONSENSUS_PRE_SCAN_DAYS = 39  # 单日/区间信号回扫：20 日保护 + 20 日 episode 间隔
SPLIT_CONSENSUS_PRICE_LOOKBACK = 140  # 价格预加载回看，覆盖 r120 + 预扫描
SPLIT_CONSENSUS_EXPOSURE_THRESHOLD = 0.30  # 行业暴露命中阈值（与 split_risk 一致）

SPLIT_CONSENSUS_INDUSTRY_FACTOR = 0.75  # 命中行业目标权重系数
SPLIT_CONSENSUS_MARKET_FACTOR = 0.80  # 全部进攻目标权重系数


@dataclass(frozen=True)
class ConsensusSplitEvent:
    """一条行业主题 ETF 拆分事件（数据库适配层装配后的纯数据）。"""

    code: str
    date: str
    date_index: int
    industry: str
    manager: str


@dataclass(frozen=True)
class SplitConsensusDay:
    """某信号日处于 L2 共识保护窗口的行业列表；空列表表示未触发。"""

    day: str
    industries: tuple[str, ...] = ()

    @property
    def active(self) -> bool:
        return bool(self.industries)


@dataclass(frozen=True)
class SplitConsensusFlags:
    """某信号日对进攻目标生效的共识风险因子与命中代码集合。"""

    day: str
    active: bool = False
    industries: tuple[str, ...] = ()
    affected_codes: frozenset[str] = frozenset()
    market_factor: float = 1.0
    industry_factor: float = 1.0


@dataclass(frozen=True)
class SplitConsensusSeries:
    """区间内每个信号日的共识风险，以及行业主题 ETF 的行业暴露映射。"""

    by_day: Mapping[str, SplitConsensusDay] = field(default_factory=dict)
    exposures: Mapping[str, Mapping[str, float]] = field(default_factory=dict)

    def for_day(self, day: str) -> SplitConsensusDay:
        item = self.by_day.get(str(day)[:10])
        if item is not None:
            return item
        return SplitConsensusDay(day=str(day)[:10])

    def flags_for_day(self, day: str, codes: Iterable[str]) -> SplitConsensusFlags:
        """组装信号日因子；只把给定代码中命中活跃行业暴露的代码列入行业腿。"""
        item = self.for_day(day)
        if not item.active:
            return SplitConsensusFlags(day=str(day)[:10])
        active = set(item.industries)
        affected = frozenset(
            str(code)
            for code in codes
            if any(
                float(weight) + 1e-12 >= SPLIT_CONSENSUS_EXPOSURE_THRESHOLD
                for industry, weight in self.exposures.get(str(code), {}).items()
                if industry in active
            )
        )
        return SplitConsensusFlags(
            day=item.day,
            active=True,
            industries=item.industries,
            affected_codes=affected,
            market_factor=SPLIT_CONSENSUS_MARKET_FACTOR,
            industry_factor=SPLIT_CONSENSUS_INDUSTRY_FACTOR,
        )


def is_industry_overheat(
    r60: float | None,
    r120: float | None,
    active_etfs: int,
) -> bool:
    """行业等权指数是否处于规则定义的过热状态。"""
    if active_etfs < SPLIT_CONSENSUS_MIN_ACTIVE_ETFS:
        return False
    if r60 is None or r120 is None:
        return False
    return r60 >= SPLIT_CONSENSUS_HOT_R60 or r120 >= SPLIT_CONSENSUS_HOT_R120


def is_l2_split_consensus(etf_count: int, manager_count: int) -> bool:
    """窗口内拆分 ETF 数与独立基金公司数是否达到 L2 强预警门槛。"""
    return (
        etf_count >= SPLIT_CONSENSUS_MIN_ETFS
        and manager_count >= SPLIT_CONSENSUS_MIN_MANAGERS
    )


def build_active_consensus_days(
    calendar: Sequence[str],
    *,
    scan_start_index: int,
    request_start_index: int,
    request_end_index: int,
    conditions_by_industry: Mapping[str, Sequence[bool]],
) -> dict[str, SplitConsensusDay]:
    """把逐行业逐日 L2 条件转成窗口内的保护日。

    ``conditions_by_industry[industry][offset]`` 对应当前自然交易日
    ``scan_start_index + offset``；同一行业首次为真开启 20 个交易日保护窗口，
    其后 20 个交易日内再次为真不重复开启；间隔超过 20 个交易日才视为新 episode。
    """
    if request_start_index > request_end_index:
        return {}
    by_day: dict[str, list[str]] = {}
    scan_len = request_end_index - scan_start_index + 1
    for industry in sorted(conditions_by_industry):
        conditions = conditions_by_industry[industry]
        last_true: int | None = None
        limit = min(len(conditions), scan_len)
        for offset in range(limit):
            if not conditions[offset]:
                continue
            day_index = scan_start_index + offset
            if last_true is not None and day_index - last_true <= SPLIT_CONSENSUS_EPISODE_GAP:
                last_true = day_index
                continue
            last_true = day_index
            active_until = min(request_end_index + 1, day_index + SPLIT_CONSENSUS_ACTIVE_DAYS)
            for active_index in range(max(day_index, request_start_index), active_until):
                if 0 <= active_index < len(calendar):
                    by_day.setdefault(calendar[active_index], []).append(industry)
    return {
        day: SplitConsensusDay(day=day, industries=tuple(sorted(set(industries))))
        for day, industries in sorted(by_day.items())
    }


__all__ = [
    "ConsensusSplitEvent",
    "SPLIT_CONSENSUS_ACTIVE_DAYS",
    "SPLIT_CONSENSUS_EXPOSURE_THRESHOLD",
    "SPLIT_CONSENSUS_HOT_R120",
    "SPLIT_CONSENSUS_HOT_R60",
    "SPLIT_CONSENSUS_INDUSTRY_FACTOR",
    "SPLIT_CONSENSUS_MARKET_FACTOR",
    "SPLIT_CONSENSUS_MIN_ACTIVE_ETFS",
    "SPLIT_CONSENSUS_MIN_ETFS",
    "SPLIT_CONSENSUS_MIN_MANAGERS",
    "SPLIT_CONSENSUS_PRE_SCAN_DAYS",
    "SPLIT_CONSENSUS_PRICE_LOOKBACK",
    "SPLIT_CONSENSUS_WINDOW",
    "SplitConsensusDay",
    "SplitConsensusFlags",
    "SplitConsensusSeries",
    "build_active_consensus_days",
    "is_industry_overheat",
    "is_l2_split_consensus",
]
