"""行业主题 ETF 份额拆分风险的纯规则层。

机制：当某行业已经经历明显上涨（前 60 日涨幅或接近 250 日高点）后，行业主题 ETF
出现份额拆分（``etf_share_scale.method='split' AND ratio>1``），说明基金公司选择在
净值高位通过拆份额降低单位价格、吸引申赎；这是零售拥挤的同步/滞后确认。规则对
该行业进攻排名降权（固定 0.20）；行业归属按 ETF 多行业暴露（最大暴露达到阈值 0.30）
匹配，并对关联的科创板/创业板/双创型小宽基联动降权（固定 0.20，按 BOARD_LINKED_INDUSTRIES 映射；
沪深/中证等大宽基不参与）；不改原始数据、不改主题份额增长因子，
也不做市场级整体降权。

时点与排除项：
- T 日拆分在 T+1 才可用于排名，排名信号日 D 要求 D > T；惩罚生效 T+1..T+40；
- 拆分前所在行业需处于“前期大涨”状态；
- 若拆分发生时或信号日处于宏观危险象限（risk_condition），视为熊市拆分，不触发；
- 同一基金公司在滚动 20 个交易日内跨至少 2 个行业拆分，视为单公司行政批量，
  不触发；未知基金公司不按批量处理。

本模块只放纯规则与数据结构，不读写数据库。
"""

from __future__ import annotations

import bisect
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pentad.finance.classification.categories import (
    BOARD_LINKED_INDUSTRIES,
    BOARD_VALUES,
    INDUSTRY_OTHER,
    board_label,
    industry_label,
)

SPLIT_ACTIVE_DAYS = 40  # 拆分日在 T，惩罚从 T+1 起生效至 T+40（交易日，约两个月）
SPLIT_HOT_R60 = 0.20  # 前 60 个交易日涨幅达到 20% 视为前期大涨
SPLIT_NEAR_HIGH_DD = -0.10  # 距 250 日高点回撤不超过 10% 视为高位
SPLIT_HIGH_MIN_BARS = 250  # 高位口径要求至少 250 根日线，排除新上市短期样本
SPLIT_MIN_R60_BARS = 61  # 计算前 60 日涨幅所需最少日线（含当日）
SPLIT_BATCH_WINDOW = 20  # 基金公司批量拆分扫描窗口（交易日，含事件当日）
SPLIT_BATCH_MIN_INDUSTRIES = 2  # 窗口内覆盖至少 2 个行业视为行政批量
SPLIT_INDUSTRY_PENALTY = 0.20  # 行业降权固定扣分，只减不加
BOARD_SPLIT_PENALTY = 0.20  # 小盘板块宽基（科创/创业/双创）集中度高，联动扣分与行业对齐；大宽基不参与
SPLIT_EXPOSURE_THRESHOLD = 0.30  # 行业暴露达到该权重（主要暴露）视为命中；最大暴露、只扣一次

SPLIT_PENALTY_KEY = "industry_split_penalty"
SPLIT_PENALTY_LABEL = "行业拆分降权"
BOARD_PENALTY_KEY = "board_split_penalty"
BOARD_PENALTY_LABEL = "宽基联动降权"

# 常见基金公司简称；仅用于无法从 ETF 名称后缀解析时的兜底。
KNOWN_MANAGERS: tuple[str, ...] = (
    "华泰柏瑞", "景顺长城", "前海开源", "交银施罗德", "工银瑞信", "汇添富", "易方达",
    "南方", "华夏", "嘉实", "富国", "广发", "国泰", "华宝", "银华", "招商", "天弘",
    "国联安", "国联", "鹏华", "博时", "景顺", "工银", "建信", "平安", "永赢", "大成",
    "华安", "中银", "万家", "摩根", "浦银", "泰康", "新华", "华富", "东财", "融通",
    "长信", "宝盈", "长城", "诺安", "海富通", "中欧", "兴全", "申万菱信", "中金",
)


@dataclass(frozen=True)
class RawSplitEvent:
    """数据库读取并计算完价格/宏观上下文的原始拆分事件。"""

    code: str
    date: str
    date_key: int
    ratio: float
    industry: str
    manager: str
    r60: float | None
    dd250: float | None
    bars: int
    risk_at_event: bool


@dataclass(frozen=True)
class SplitEvent:
    """完成行业、热度、批量、熊市过滤后的拆分事件评估结果。"""

    code: str
    date: str
    date_key: int
    ratio: float
    industry: str
    manager: str
    r60: float | None
    dd250: float | None
    bars: int
    risk_at_event: bool
    hot: bool
    manager_batch: bool

    @property
    def eligible(self) -> bool:
        return (
            self.hot
            and not self.risk_at_event
            and not self.manager_batch
            and self.industry not in ("", INDUSTRY_OTHER)
        )

    @property
    def skip_reason(self) -> str | None:
        if not self.hot:
            return "not_hot"
        if self.risk_at_event:
            return "bear_market"
        if self.manager_batch:
            return "manager_batch"
        if self.industry in ("", INDUSTRY_OTHER):
            return "industry_other"
        return None


@dataclass(frozen=True)
class ActiveSplitIndustry:
    """信号日处于拆分风险窗口的一个行业及其触发的拆分事件。"""

    industry: str
    events: tuple[SplitEvent, ...]
    label_override: str | None = None
    active_from: str | None = None  # 本轮最早事件 T+1
    active_until: str | None = None  # 最晚事件 T+40 交易日
    remaining_days: int | None = None  # 截至信号日剩余生效交易日（含当日）

    @property
    def kind(self) -> str:
        return "industry"

    @property
    def penalty(self) -> float:
        return SPLIT_INDUSTRY_PENALTY

    @property
    def factor_key(self) -> str:
        return SPLIT_PENALTY_KEY

    @property
    def factor_label(self) -> str:
        return SPLIT_PENALTY_LABEL

    @property
    def label(self) -> str:
        return self.label_override or industry_label(self.industry) or self.industry

    @property
    def event_dates(self) -> tuple[str, ...]:
        return tuple(sorted({event.date for event in self.events}))

    @property
    def window_suffix(self) -> str:
        if not self.active_until:
            return ""
        suffix = f"；生效至 {self.active_until}"
        if self.remaining_days is not None:
            suffix += f"（剩余 {self.remaining_days} 交易日）"
        return suffix

    @property
    def note(self) -> str:
        dates = "、".join(self.event_dates)
        return (
            f"{self.label}前期大涨后出现份额拆分（{dates}），"
            f"进攻排名扣 {SPLIT_INDUSTRY_PENALTY:.2f} 分{self.window_suffix}"
        )


@dataclass(frozen=True)
class ActiveBoardRisk:
    """信号日因关联行业拆分而生效的宽基联动风险。"""

    board: str
    linked_industries: tuple[str, ...]
    hits: tuple[ActiveSplitIndustry, ...]
    label_override: str | None = None

    @property
    def kind(self) -> str:
        return "board"

    @property
    def penalty(self) -> float:
        return BOARD_SPLIT_PENALTY

    @property
    def label(self) -> str:
        return self.label_override or board_label(self.board) or self.board

    @property
    def factor_key(self) -> str:
        return BOARD_PENALTY_KEY

    @property
    def factor_label(self) -> str:
        return BOARD_PENALTY_LABEL

    @property
    def event_dates(self) -> tuple[str, ...]:
        return tuple(sorted({date for hit in self.hits for date in hit.event_dates}))

    @property
    def active_from(self) -> str | None:
        values = [hit.active_from for hit in self.hits if hit.active_from]
        return min(values) if values else None

    @property
    def active_until(self) -> str | None:
        values = [hit.active_until for hit in self.hits if hit.active_until]
        return max(values) if values else None

    @property
    def remaining_days(self) -> int | None:
        values = [hit.remaining_days for hit in self.hits if hit.remaining_days is not None]
        return max(values) if values else None

    @property
    def window_suffix(self) -> str:
        if not self.active_until:
            return ""
        suffix = f"；生效至 {self.active_until}"
        if self.remaining_days is not None:
            suffix += f"（剩余 {self.remaining_days} 交易日）"
        return suffix

    @property
    def note(self) -> str:
        hit_industries = "、".join(
            industry_label(item.industry) or item.industry for item in self.hits
        )
        dates = "、".join(self.event_dates)
        return (
            f"{self.label}关联行业（{hit_industries}）前期大涨后出现份额拆分"
            f"（{dates}），进攻排名扣 {BOARD_SPLIT_PENALTY:.2f} 分{self.window_suffix}"
        )


@dataclass(frozen=True)
class DaySplitRisk:
    """某信号日生效的行业拆分风险与宽基联动风险；熊市时 active 为空。

    would_be_active / would_be_boards 保留“若忽略熊市过滤原本会生效”的风险，
    仅用于排名明细解释熊市清空，不参与任何扣分。
    """

    day: str
    bear_market: bool
    active: tuple[ActiveSplitIndustry, ...]
    boards: tuple[ActiveBoardRisk, ...] = ()
    would_be_active: tuple[ActiveSplitIndustry, ...] = ()
    would_be_boards: tuple[ActiveBoardRisk, ...] = ()

    def active_industries(self) -> frozenset[str]:
        return frozenset(item.industry for item in self.active)

    def active_boards(self) -> frozenset[str]:
        return frozenset(item.board for item in self.boards)

    def for_industry(self, industry: str | None) -> ActiveSplitIndustry | None:
        if industry is None or industry in ("", INDUSTRY_OTHER):
            return None
        for item in self.active:
            if item.industry == industry:
                return item
        return None

    def for_board(self, board: str | None) -> ActiveBoardRisk | None:
        if board is None or board not in BOARD_LINKED_INDUSTRIES:
            return None
        for item in self.boards:
            if item.board == board:
                return item
        return None

    def exposure_hit(
        self,
        exposures: Mapping[str, float] | None,
        threshold: float | None = None,
    ) -> tuple[ActiveSplitIndustry, float] | None:
        """按多行业暴露找命中的活跃行业；取暴露最大者，达到阈值才命中。

        多行业同时活跃时只取最大暴露对应行业，不做叠加；相同暴露按行业代码排序。
        """
        if not exposures:
            return None
        limit = SPLIT_EXPOSURE_THRESHOLD if threshold is None else float(threshold)
        active_by_industry = {item.industry: item for item in self.active}
        best: tuple[ActiveSplitIndustry, float] | None = None
        for industry, raw_weight in exposures.items():
            item = active_by_industry.get(str(industry))
            if item is None:
                continue
            weight = float(raw_weight)
            if weight <= 0 or weight + 1e-9 < limit:
                continue
            if (
                best is None
                or weight > best[1]
                or (weight == best[1] and item.industry < best[0].industry)
            ):
                best = (item, weight)
        return best

    def would_be_penalty_hit_detail(
        self,
        industry: str | None = None,
        board: str | None = None,
        exposures: Mapping[str, float] | None = None,
        threshold: float | None = None,
    ) -> tuple[ActiveSplitIndustry | ActiveBoardRisk | None, float | None]:
        """熊市清空日：返回若忽略熊市过滤原本会命中的风险（仅用于解释，不扣分）。"""
        if not self.would_be_active and not self.would_be_boards:
            return None, None
        virtual = DaySplitRisk(
            day=self.day,
            bear_market=False,
            active=self.would_be_active,
            boards=self.would_be_boards,
        )
        return virtual.penalty_hit_detail(
            industry=industry,
            board=board,
            exposures=exposures,
            threshold=threshold,
        )

    def penalty_hit_detail(
        self,
        industry: str | None = None,
        board: str | None = None,
        exposures: Mapping[str, float] | None = None,
        threshold: float | None = None,
    ) -> tuple[ActiveSplitIndustry | ActiveBoardRisk | None, float | None]:
        """返回命中惩罚与行业暴露权重；行业优先，行业与宽基不叠加。

        `exposures` 不为 None 时按多行业权重与阈值判断行业命中；为 None 时保留
        单值 `industry` 精确匹配（兼容旧调用/无暴露测试）。行业未命中再查宽基联动。
        """
        if exposures is not None:
            hit = self.exposure_hit(exposures, threshold)
            if hit is not None:
                return hit[0], hit[1]
        elif industry is not None and industry not in ("", INDUSTRY_OTHER):
            item = self.for_industry(industry)
            if item is not None:
                return item, None
        board_item = self.for_board(board)
        if board_item is not None:
            return board_item, None
        return None, None

    def penalty_hit(
        self,
        industry: str | None = None,
        board: str | None = None,
        exposures: Mapping[str, float] | None = None,
        threshold: float | None = None,
    ) -> ActiveSplitIndustry | ActiveBoardRisk | None:
        """返回一只 ETF 命中的拆分惩罚；行业优先，行业与宽基不叠加。"""
        item, _ = self.penalty_hit_detail(
            industry=industry,
            board=board,
            exposures=exposures,
            threshold=threshold,
        )
        return item

    def penalty_for_industry(self, industry: str | None) -> float:
        item = self.for_industry(industry)
        return item.penalty if item is not None else 0.0

    def penalty_for_board(self, board: str | None) -> float:
        item = self.for_board(board)
        return item.penalty if item is not None else 0.0


@dataclass(frozen=True)
class SplitRiskSeries:
    """区间内所有信号日的行业拆分风险、宽基联动风险与归属映射。"""

    industries: Mapping[str, str]  # code -> 主行业（仅静态行业主题）
    by_day: Mapping[str, DaySplitRisk]
    events: tuple[SplitEvent, ...] = ()
    boards: Mapping[str, str] = field(default_factory=dict)  # code -> board（仅宽基）
    exposures: Mapping[str, Mapping[str, float]] = field(default_factory=dict)  # code -> {行业: 权重}
    industry_labels: Mapping[str, str] = field(default_factory=dict)  # 行业代码 -> 展示标签
    board_labels: Mapping[str, str] = field(default_factory=dict)  # 板块代码 -> 展示标签

    def for_day(self, day: str) -> DaySplitRisk:
        risk = self.by_day.get(day)
        if risk is not None:
            return risk
        return DaySplitRisk(day=day, bear_market=False, active=())

    def industry_of(self, code: str) -> str | None:
        return self.industries.get(code)

    def board_of(self, code: str) -> str | None:
        return self.boards.get(code)

    def exposure_of(self, code: str) -> Mapping[str, float] | None:
        exposure = self.exposures.get(code)
        if exposure:
            return exposure
        primary = self.industries.get(code)
        return {primary: 1.0} if primary else None

    def industry_label_of(self, value: str | None) -> str | None:
        if value is None:
            return None
        return self.industry_labels.get(str(value)) or industry_label(value)

    def board_label_of(self, value: str | None) -> str | None:
        if value is None:
            return None
        return self.board_labels.get(str(value)) or board_label(value)


def penalty_factor_row(
    active: ActiveSplitIndustry | ActiveBoardRisk | None,
    exposure: float | None = None,
) -> dict[str, Any] | None:
    """生成排名因子明细中的拆分风险惩罚行（行业或宽基联动）；无命中返回 None。"""
    if active is None:
        return None
    note = active.note
    if exposure is not None:
        note = f"{note}；本 ETF 该行业暴露 {exposure:.0%}"
    return {
        "key": active.factor_key,
        "label": active.factor_label,
        "kind": "num",
        "value": None,
        "z": None,
        "weight": None,
        "contrib": round(-active.penalty, 6),
        "note": note,
    }


def split_hit_payload(
    hit: ActiveSplitIndustry | ActiveBoardRisk | None,
    exposure: float | None = None,
) -> dict[str, Any] | None:
    """把命中的行业/宽基风险转成排名明细 JSON（窗口、事件日期与剩余天数）。"""
    if hit is None:
        return None
    payload: dict[str, Any] = {
        "kind": hit.kind,
        "label": hit.label,
        "industry": None,
        "industry_label": None,
        "board": None,
        "board_label": None,
        "hit_industries": [],
        "hit_industry_labels": [],
        "event_dates": list(hit.event_dates),
        "active_from": hit.active_from,
        "active_until": hit.active_until,
        "remaining_days": hit.remaining_days,
        "exposure": None if exposure is None else round(float(exposure), 6),
        "penalty": hit.penalty,
        "note": hit.note,
    }
    if hit.kind == "industry":
        industry_hit = hit
        assert isinstance(industry_hit, ActiveSplitIndustry)
        payload["industry"] = industry_hit.industry
        payload["industry_label"] = industry_hit.label
    else:
        board_hit = hit
        assert isinstance(board_hit, ActiveBoardRisk)
        payload["board"] = board_hit.board
        payload["board_label"] = board_hit.label
        payload["hit_industries"] = [item.industry for item in board_hit.hits]
        payload["hit_industry_labels"] = [item.label for item in board_hit.hits]
    return payload


def split_status_payload(
    risk: DaySplitRisk | None,
    active: ActiveSplitIndustry | ActiveBoardRisk | None,
    active_exposure: float | None,
    bear_active: ActiveSplitIndustry | ActiveBoardRisk | None = None,
    bear_exposure: float | None = None,
) -> dict[str, Any]:
    """单只候选的拆分风险状态：active / bear_cleared / none + 命中细节。"""
    if active is not None:
        status = "active"
    elif bear_active is not None:
        status = "bear_cleared"
    else:
        status = "none"
    return {
        "status": status,
        "bear_market": bool(risk.bear_market) if risk is not None else False,
        "penalty": active.penalty if active is not None else 0.0,
        "hit": split_hit_payload(active, active_exposure),
        "would_be_hit": split_hit_payload(bear_active, bear_exposure),
    }


def _industry_summary(item: ActiveSplitIndustry) -> dict[str, Any]:
    return {
        "industry": item.industry,
        "label": item.label,
        "event_dates": list(item.event_dates),
        "active_from": item.active_from,
        "active_until": item.active_until,
        "remaining_days": item.remaining_days,
        "penalty": item.penalty,
    }


def _board_summary(item: ActiveBoardRisk) -> dict[str, Any]:
    return {
        "board": item.board,
        "label": item.label,
        "hit_industries": [hit.industry for hit in item.hits],
        "hit_industry_labels": [hit.label for hit in item.hits],
        "linked_industries": list(item.linked_industries),
        "event_dates": list(item.event_dates),
        "active_from": item.active_from,
        "active_until": item.active_until,
        "remaining_days": item.remaining_days,
        "penalty": item.penalty,
    }


def day_split_risk_payload(risk: DaySplitRisk | None) -> dict[str, Any]:
    """当日拆分风险总览（写进排名明细顶层，页面无需逐只展开也能看到）。"""
    if risk is None:
        return {
            "day": None,
            "bear_market": False,
            "active_industries": [],
            "active_boards": [],
            "would_be_industries": [],
            "would_be_boards": [],
        }
    would_industries = risk.would_be_active if risk.bear_market else ()
    would_boards = risk.would_be_boards if risk.bear_market else ()
    return {
        "day": risk.day,
        "bear_market": risk.bear_market,
        "active_industries": [_industry_summary(item) for item in risk.active],
        "active_boards": [_board_summary(item) for item in risk.boards],
        "would_be_industries": [_industry_summary(item) for item in would_industries],
        "would_be_boards": [_board_summary(item) for item in would_boards],
    }


def manager_of(name: str | None) -> str:
    """从 ETF 名称提取基金公司简称；仅用于同公司批量拆分识别。"""
    if not name:
        return ""
    text = str(name).strip()
    if "ETF" in text:
        suffix = text.rsplit("ETF", 1)[1].strip()
        if suffix:
            return suffix[:8]
    for manager in KNOWN_MANAGERS:
        if manager in text:
            return manager
    return ""


def is_hot_split(r60: float | None, dd250: float | None, bars: int) -> bool:
    """拆分前板块是否经历明显上涨：60 日涨超 20%，或接近 250 日高点且 60 日为正。"""
    if bars < SPLIT_MIN_R60_BARS or r60 is None:
        return False
    if r60 >= SPLIT_HOT_R60:
        return True
    return (
        bars >= SPLIT_HIGH_MIN_BARS
        and dd250 is not None
        and dd250 >= SPLIT_NEAR_HIGH_DD
        and r60 > 0.0
    )


def _event_position(calendar: Sequence[str], date: str) -> int:
    pos = bisect.bisect_left(calendar, date)
    if pos < len(calendar) and calendar[pos] == date:
        return pos
    return pos - 1


def evaluate_split_events(
    raw_events: Sequence[RawSplitEvent],
    calendar: Sequence[str],
) -> tuple[SplitEvent, ...]:
    """评估拆分的热度、熊市与单公司批量状态；结果按日期、代码升序。"""
    ordered = sorted(raw_events, key=lambda item: (item.date, item.code))
    positions = [_event_position(calendar, item.date) for item in ordered]
    events: list[SplitEvent] = []
    for index, raw in enumerate(ordered):
        current_pos = positions[index]
        batch = False
        if raw.manager and current_pos >= 0:
            industries: set[str] = set()
            # 同一基金公司在滚动窗口内跨行业拆分即视为行政批量；同日多只拆分需整体计入，
            # 因此扫描同日及之前（positions 相同）的全部事件，而不是只看向前已排序的代码。
            for other_index, other in enumerate(ordered):
                other_pos = positions[other_index]
                if other_pos < 0 or other_pos > current_pos:
                    continue
                if current_pos - other_pos >= SPLIT_BATCH_WINDOW:
                    continue
                if other.manager == raw.manager and other.industry:
                    industries.add(other.industry)
            batch = len(industries) >= SPLIT_BATCH_MIN_INDUSTRIES
        hot = is_hot_split(raw.r60, raw.dd250, raw.bars)
        events.append(
            SplitEvent(
                code=raw.code,
                date=raw.date,
                date_key=raw.date_key,
                ratio=raw.ratio,
                industry=raw.industry,
                manager=raw.manager,
                r60=raw.r60,
                dd250=raw.dd250,
                bars=raw.bars,
                risk_at_event=raw.risk_at_event,
                hot=hot,
                manager_batch=batch,
            )
        )
    return tuple(events)


def build_daily_split_risk(
    signal_days: Sequence[str],
    calendar: Sequence[str],
    events: Sequence[SplitEvent],
    signal_risk: Mapping[str, bool],
    *,
    board_linked_industries: Mapping[str, Sequence[str]] | None = None,
    industry_labels: Mapping[str, str] | None = None,
    board_labels: Mapping[str, str] | None = None,
) -> tuple[DaySplitRisk, ...]:
    """按信号日汇总生效的拆分风险行业；严格 T+1 且熊市信号日清空。"""
    calendar_index = {day: idx for idx, day in enumerate(calendar)}
    event_positions = {id(event): _event_position(calendar, event.date) for event in events}
    links = board_linked_industries or BOARD_LINKED_INDUSTRIES
    board_values = tuple(links.keys()) if board_linked_industries is not None else BOARD_VALUES
    labels = industry_labels or {}
    board_label_overrides = board_labels or {}
    out: list[DaySplitRisk] = []
    for day in signal_days:
        day_pos = calendar_index.get(day, _event_position(calendar, day))
        grouped: dict[str, list[SplitEvent]] = {}
        for event in events:
            if not event.eligible or event.date >= day:
                continue
            event_pos = event_positions[id(event)]
            if event_pos < 0:
                continue
            distance = day_pos - event_pos
            if 1 <= distance <= SPLIT_ACTIVE_DAYS:
                grouped.setdefault(event.industry, []).append(event)
        active_items: list[ActiveSplitIndustry] = []
        for industry in sorted(grouped):
            industry_events = tuple(grouped[industry])
            positions = [
                event_positions[id(event)]
                for event in industry_events
                if event_positions[id(event)] >= 0
            ]
            min_pos = min(positions) if positions else -1
            max_pos = max(positions) if positions else -1
            active_from = (
                calendar[min(min_pos + 1, len(calendar) - 1)] if min_pos >= 0 else None
            )
            active_until = (
                calendar[min(max_pos + SPLIT_ACTIVE_DAYS, len(calendar) - 1)]
                if max_pos >= 0
                else None
            )
            remaining_days = (
                max(max_pos + SPLIT_ACTIVE_DAYS - day_pos + 1, 0)
                if max_pos >= 0
                else None
            )
            active_items.append(
                ActiveSplitIndustry(
                    industry=industry,
                    events=industry_events,
                    label_override=labels.get(industry),
                    active_from=active_from,
                    active_until=active_until,
                    remaining_days=remaining_days,
                )
            )
        active = tuple(active_items)
        active_boards = []
        for board in board_values:
            linked = tuple(links.get(board, ()))
            hits = tuple(item for item in active if item.industry in linked)
            if hits:
                active_boards.append(
                    ActiveBoardRisk(
                        board=board,
                        linked_industries=linked,
                        hits=hits,
                        label_override=board_label_overrides.get(board),
                    )
                )
        if bool(signal_risk.get(day, False)):
            out.append(
                DaySplitRisk(
                    day=day,
                    bear_market=True,
                    active=(),
                    boards=(),
                    would_be_active=active,
                    would_be_boards=tuple(active_boards),
                )
            )
        else:
            out.append(
                DaySplitRisk(
                    day=day,
                    bear_market=False,
                    active=active,
                    boards=tuple(active_boards),
                )
            )
    return tuple(out)


def split_clean_trigger_days(
    events: Sequence[SplitEvent],
    calendar: Sequence[str],
    by_day: Mapping[str, DaySplitRisk],
) -> frozenset[str]:
    """返回所有有效拆分事件对应的 T+1 触发检查日（信号日未被熊市清空风险）。

    T 日拆分在 T+1 才可用：对每个 eligible 事件找严格晚于事件日的第一个交易日，
    若该日拆分风险非熊市且已生成行业/宽基风险，则视为触发日。用于全天候
    “T+1 命中持仓即 clean”执行规则；同一日多个事件只算一次。
    """
    out: set[str] = set()
    for event in events:
        if not event.eligible:
            continue
        idx = bisect.bisect_right(calendar, event.date)
        if idx >= len(calendar):
            continue
        day = calendar[idx]
        risk = by_day.get(day)
        if risk is None or risk.bear_market:
            continue
        if risk.active or risk.boards:
            out.add(day)
    return frozenset(out)


__all__ = [
    "ActiveBoardRisk",
    "ActiveSplitIndustry",
    "BOARD_PENALTY_KEY",
    "BOARD_PENALTY_LABEL",
    "BOARD_SPLIT_PENALTY",
    "DaySplitRisk",
    "RawSplitEvent",
    "SPLIT_ACTIVE_DAYS",
    "SPLIT_BATCH_MIN_INDUSTRIES",
    "SPLIT_BATCH_WINDOW",
    "SPLIT_HIGH_MIN_BARS",
    "SPLIT_HOT_R60",
    "SPLIT_EXPOSURE_THRESHOLD",
    "SPLIT_INDUSTRY_PENALTY",
    "SPLIT_NEAR_HIGH_DD",
    "SPLIT_PENALTY_KEY",
    "SPLIT_PENALTY_LABEL",
    "SplitEvent",
    "SplitRiskSeries",
    "build_daily_split_risk",
    "evaluate_split_events",
    "is_hot_split",
    "manager_of",
    "penalty_factor_row",
    "split_clean_trigger_days",
]
