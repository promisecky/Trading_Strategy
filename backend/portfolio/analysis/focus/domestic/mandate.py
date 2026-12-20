"""第十轮资金规则。2020 年科创尚未具备预热条件，小盘单独入场曾经获利。
2024 年 1 月与 2026 年 7 月的未确认小盘交易承压，因此只在科创可运行后试验降低额度。
黄金在 2017 年反复穿越均线，2026 年有快速反弹。使用固定周期和波动缓冲。
国债与货币基金用真实持仓，不预支卖款。所有上限只决定新单，不追溯调整。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from portfolio.analysis.focus.continuous.execution import Assets, Pool
from portfolio.analysis.focus.continuous.launch import idle_dates
from portfolio.analysis.focus.domestic.history import BOND, GOLD, MONEY, RULE
from portfolio.analysis.focus.domestic.policy import TREND, Allocation, _signal
from portfolio.analysis.focus.profiles import MONTH, Asset
from portfolio.analysis.focus.refine import BUY, HIGH, SELL, SMALL, WEEK, Events, recent_buys

FULL = 20  # 小盘未获科创确认时的原额度，单位为百分数
STEPS = (10, 15, FULL)  # 原额度的一半、四分之三、全部
PCT = 100
# 黄金预算、检查间隔、缓冲宽度。相对 200 日均线两侧各一倍近期日收益标准差。
GOLD_RULES = {"plain": (10, MONTH, 0.0), "band": (10, MONTH, 1.0), "plus": (15, MONTH, 1.0), "week": (10, WEEK, 1.0)}
# 防守基金、开仓上限、仅三只权益全部休息时持有。
FIXED = {"b10": (BOND, 10, False), "b20": (BOND, 20, False), "b30": (BOND, 30, False), "m20": (MONEY, 20, False)}
FLEX = {"idleB": (BOND, 40, True), "idleM": (MONEY, 40, True)}
DEFENSE = {**FIXED, **FLEX}


@dataclass(frozen=True)
class Policy:
    single: int = FULL
    gold: str = "plain"
    defense: str = "b10"

    def __post_init__(self) -> None:
        if self.single not in STEPS or self.gold not in GOLD_RULES or self.defense not in DEFENSE:
            raise ValueError("不在预定的组合内")

    @property
    def name(self) -> str:
        return f"s{self.single}_{self.gold}_{self.defense}"


def scale(core: Assets, days: list[str], ready: str | None, raw: Events, size: int) -> Assets:
    if size not in STEPS:
        raise ValueError("小盘预算档位错误")
    if not ready or size == FULL:
        return core
    paired = recent_buys(raw, days, WEEK)
    a = core[SMALL]
    fs = {
        d: f if d < ready or d in paired else replace(f, weight=f.weight * size / FULL) for d, f in a.features.items()
    }
    return {**core, SMALL: replace(a, features=fs)}


def reserve_events(days: list[str], signals: list[Events], idle: bool, offset: int) -> Events:
    """长期持有或休息时持有，权益发出买点立即排卖，不依赖次日能否成交。"""
    if not 0 <= offset < MONTH:
        raise ValueError("复核日错误")
    free = idle_dates(signals, days) if idle else set(days)
    events = {d: BUY for d in days[offset::MONTH] if d in free}
    if idle:
        for d in days:
            if d not in free:
                events[d] = SELL
    return events


def _extra(asset: Asset, slots: int, size: int, events: Events) -> Asset:
    fs = {d: replace(f, weight=size * slots / PCT) for d, f in asset.features.items()}
    return replace(asset, features=fs, events={RULE: events})


def assemble(
    core: Assets, pool: Pool, adds: Assets, days: list[str], plan: Policy, offset: int = 0, window: int = TREND
) -> tuple[Assets, Pool]:
    """组合只交易黄金和一种防守基金。头寸总值由独立的逐单现金账本约束。"""
    gold_size, step, band = GOLD_RULES[plan.gold]
    code, amount, idle = DEFENSE[plan.defense]
    book = {**pool, GOLD: RULE, code: RULE}
    slots = len(book)
    if slots != len(pool) + 2 or not days or days != sorted(set(days)):
        raise ValueError("资产重复或交易日历错误")
    merged = {}
    for c in pool:
        a = core[c]
        fs = {d: replace(f, weight=f.weight * HIGH * slots) for d, f in a.features.items()}
        merged[c] = replace(a, features=fs)
    # 五日检查等于四条不重叠的二十日检查序列，起点不受未来交易日数量影响。
    events: Events = {}
    for phase in range(offset % step, MONTH, step):
        p = Allocation(GOLD, gold_size, window, offset=phase, band=band)
        events.update(_signal(adds[GOLD], {}, days[0], p)[0])
    merged[GOLD] = _extra(adds[GOLD], slots, gold_size, dict(sorted(events.items())))
    signals = [core[c].events[k] for c, k in pool.items()]
    merged[code] = _extra(adds[code], slots, amount, reserve_events(days, signals, idle, offset))
    return merged, book
