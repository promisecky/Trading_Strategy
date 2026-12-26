"""进攻策略日频核心分 + 排名缓冲带: 每日评分, 每 5 个交易日换仓, 跌出前 15 才卖。

核心认知(2022-01..2026-11, 236 个五日采样日, A股指数型-股票 + 规模≥2亿):
- 15 个窗口描述子做岭回归定权没有样本外效果(扩张窗口 OOS 为负); 固定符号的因子
  在 2022-2026 每年截面 IC 为正, 权重不随年份调整。
- 2026-11 最终修复: 删除 vol20 与 hist_norm 两个因子。前者 IC 不显著、低波五分位
  长期跑输; 后者与 z20 截面相关约 0.55, 控制 z20 后边际贡献为负。当前策略分为 6 因子。
- 因子方向: 深回撤(dd60)、短期超跌(z20)、长动量(r250)为正; 份额拥挤
  (flow_z_60)与放量(amount_z_60)为负; 穿轴天数(zero_cross_age)为正。
  份额拥挤是"反向"因子: 净流入越多, 后续越弱。
- 5 日全换: 毛 11.8%/年、回撤 25.1%; 扣一跳价差 + 万1.5 佣金后净 6.8%、回撤 27.9%。
- 排名缓冲带: 已持有名字跌出前 15 才卖, 每期换出 3.79/5 -> 2.90/5, 净 8.7%/年、
  回撤 25.3%; 毛收益同时从 68.5% 升到 74.1%, 不是单纯省成本。
- 沪深300 年线门控曾把回撤压到 15.7%, 但扩张窗口 walk-forward 只有 +2~5%/年
  (2024 年被 9 月底急涨甩下车), 未落地。
- 高位高波单边扣分: vol20≥45% 且收盘在 250 交易日最高价 3% 以内时总分 −0.10, 只减不加。
  2022-2026 累计 48.8%→52.1%(2024 +34.9%→+37.8%), 2015-2021 59.2%→59.7%; 事件口径
  命中名 5 日超额两段同为负(-0.3~-0.5%)但按节点聚类 t 仅 -0.3~-1.3, 定位是尾部保险而非 alpha。
  曾试 −0.20/10% 宽口径: 熔涨日几乎全市场命中(2024-10-08 数千行), 等于把最强的动量名换出,
  同一段反而 -5.7pp; 只在"贴着年内新高"时扣分两段才都不亏。单用"高波动"更不稳(2015-21 +16pp、
  2022-26 -5.5pp), 必须与"年内高位"成对; 老登波动 8-20% 天然豁免, 低波高位(正常估值抬升)不罚。
  白酒/光伏/新能源/半导体在 2019-2021 最好名次 6-13、从未进前 5, 该规则对它们无感。
- 拆分风险降权(v10): 行业主题 ETF 在板块前期大涨后出现份额拆分(ratio>1)，从 T+1 起
  40 个交易日内对同行业 ETF 固定扣 0.20 分；关联的科创板/创业板/双创型宽基命中关联行业
  固定扣 0.20 分（仅科创/创业/双创小宽基，大宽基不参与；行业优先、不叠加）。
  单公司跨行业行政批量拆分、熊市拆分、T 日不可用与未分类行业不触发。只作用于进攻排名，行业/同板块内部相对排序不变。

时点纪律: 只用 signal 日及之前的行情/份额; MACD 用全历史递推序列, 不引用未来数据。
本文件只放纯计算; 取数与单日建仓在 core_data.py。
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from collections.abc import Mapping, Sequence
from typing import Any

from pentad.finance.marketdata.kline import states as macd_states
from pentad.finance.marketdata.prices import raw_price_series
from pentad.finance.rankings.market_split_factor import MarketSplitFactor
from pentad.finance.rankings.scoring.ranks import average_ranks
from pentad.finance.rankings.split_risk import (
    ActiveBoardRisk,
    ActiveSplitIndustry,
    DaySplitRisk,
    penalty_factor_row,
    split_status_payload,
)

# 调仓网格常量集中在 constants.py；改 CORE_ANCHOR 会平移整条网格，必须重建排名事实。
MIN_RANK_SAMPLE = 20  # 截面秩最低样本; 不足时所有因子中性 0, 策略分没有区分度
CORE_WEIGHTS: dict[str, float] = {
    # 2026-11 修复: vol20 与 hist_norm 已从因子列表中删除。
    # 高波尾部风险仍由 high_vol_penalty 单独承担。
    "dd60": 0.20,
    "z20": 0.20,
    "r250": 0.10,
    "flow_z_60": -0.15,
    "amount_z_60": -0.10,
    "zero_cross_age": 0.10,
}
CORE_FEATURES: tuple[str, ...] = tuple(CORE_WEIGHTS)  # 顺序与权重表一致
FACTOR_LABELS: dict[str, str] = {
    "dd60": "60日回撤",
    "z20": "20日超跌",
    "r250": "250日动量",
    "flow_z_60": "5日份额拥挤",
    "amount_z_60": "5日放量",
    "zero_cross_age": "MACD穿轴天数",
}
FACTOR_KINDS: dict[str, str] = {  # 前端格式化用: pct 百分比 / num 纯数值 / days 天数
    "dd60": "pct",
    "z20": "num",
    "r250": "pct",
    "flow_z_60": "num",
    "amount_z_60": "num",
    "zero_cross_age": "days",
}
MACD_BARS = 60  # 柱体形状与穿轴天数的观察窗
HIGH_VOL_MIN = 0.45  # 年化 20 日波动: 老登多在 9-20%, 双创顶部 57-94%, 45% 只命中极端段
HIGH_POS_WINDOW = 250  # 年内高位口径; 60 日口径会把回撤中的反弹也算成高位
HIGH_POS_DRAWDOWN = -0.03  # 贴年内新高才算疯牛; 放宽到 10% 会在熔涨日全市场命中, 反而跑输
HIGH_VOL_PENALTY = 0.10  # 策略分单边扣减(只减不加); 约等于半个因子的权重, 不改变主线排序


def _finite(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    return number if math.isfinite(number) else math.nan


def _key_date(key: int) -> str:
    return f"{key // 10000:04d}-{key // 100 % 100:02d}-{key % 100:02d}"


def rank_z(values: Sequence[float]) -> list[float]:
    """当日截面百分位(并列取平均), 映射到 [-1, 1]; 缺失给 0(中性)。

    不用标准差 z: 离散量(穿轴天数)在长尾下会被单个极值压扁, 秩变换更稳。
    """
    out = [0.0] * len(values)
    idx = [i for i, value in enumerate(values) if math.isfinite(value)]
    n = len(idx)
    if n < MIN_RANK_SAMPLE:
        return out
    ranks = average_ranks([values[i] for i in idx])
    for pos, i in enumerate(idx):
        out[i] = (ranks[pos] / (n + 1) - 0.5) * 2
    return out


def _macd_shape(out: dict[str, float], series: Any, signal: str) -> None:
    """只保留穿轴年龄; MACD 柱体强度已从因子列表删除。"""
    if series is None:
        return
    key = int(signal.replace("-", ""))
    labels = series.labels
    idx = bisect_left(labels, key)
    if idx < MACD_BARS or idx >= len(labels) or labels[idx] != key:
        return
    lo = idx - MACD_BARS + 1
    dif = [_finite(series.dif[i]) for i in range(lo, idx + 1)]
    dea = [_finite(series.dea[i]) for i in range(lo, idx + 1)]
    if any(not math.isfinite(v) for v in dif + dea):
        return
    age = float(MACD_BARS)
    for i in range(MACD_BARS - 1, 0, -1):
        if (dif[i] - dea[i] > 0) != (dif[i - 1] - dea[i - 1] > 0):
            age = float(MACD_BARS - 1 - i)
            break
    out["zero_cross_age"] = age


def high_vol_penalty(features: dict[str, float]) -> float:
    """年内高位 + 高波动的单边扣分: 条件不满足或数据不足都返回 0, 只减不加。"""
    vol = _finite(features.get("vol20"))
    dd = _finite(features.get("dd250"))
    if not (math.isfinite(vol) and math.isfinite(dd)):
        return 0.0
    if vol >= HIGH_VOL_MIN and dd >= HIGH_POS_DRAWDOWN:
        return HIGH_VOL_PENALTY
    return 0.0


def describe(
    row: dict[str, Any],
    bars: Sequence[dict[str, Any]],
    shares: Sequence[dict[str, Any]],
    series: Any,
    signal: str,
) -> dict[str, float]:
    """窗口内描述子; 不足样本或数据缺失给 NaN, 由 rank_z 转成中性 0。"""
    out = {name: math.nan for name in CORE_FEATURES}
    if len(bars) < 2:
        return out
    out["dd60"] = _finite(row.get("dd60"))
    out["r250"] = _finite(row.get("r250"))
    vol20 = _finite(row.get("vol20"))
    out["vol20"] = vol20
    r20 = _finite(row.get("r20"))
    if len(bars) >= 61 and math.isfinite(r20) and math.isfinite(vol20) and vol20:
        out["z20"] = r20 / (vol20 / math.sqrt(252) * math.sqrt(20))
    if len(bars) >= 60:
        prices, _basis = raw_price_series(bars, 60)
        if prices:
            amounts = [float(b["volume"]) * price for b, price in zip(bars[-60:], prices)]
            sd = statistics.pstdev(amounts)
            if sd and math.isfinite(sd):
                out["amount_z_60"] = (statistics.fmean(amounts[-5:]) - statistics.fmean(amounts)) / sd
    if len(shares) >= 21:
        growths = [
            float(shares[i]["shares_yi"]) / float(shares[i - 5]["shares_yi"]) - 1
            for i in range(5, len(shares))
            if shares[i - 5].get("shares_yi") and shares[i].get("shares_yi")
        ]
        flow = _finite(row.get("flow_5d"))
        sd_f = statistics.pstdev(growths) if len(growths) > 1 else 0.0
        if math.isfinite(flow) and len(growths) >= 15 and sd_f and math.isfinite(sd_f):
            out["flow_z_60"] = (flow - statistics.fmean(growths)) / sd_f
    if len(bars) >= HIGH_POS_WINDOW:
        peak = max(float(b["close"]) for b in bars[-HIGH_POS_WINDOW:])
        if peak:
            out["dd250"] = float(bars[-1]["close"]) / peak - 1
    _macd_shape(out, series, signal)
    return out


def factor_rows(
    features: dict[str, float],
    z: dict[str, float],
    split: ActiveSplitIndustry | ActiveBoardRisk | None = None,
    split_exposure: float | None = None,
    market_split: MarketSplitFactor | None = None,
    bear_cleared: ActiveSplitIndustry | ActiveBoardRisk | None = None,
    bear_exposure: float | None = None,
) -> list[dict[str, Any]]:
    """单只标的的 6 因子拆解 + 拆分扣分行/熊市清空说明行 + 市场级拆分事实行。"""
    out = []
    for name in CORE_FEATURES:
        value = _finite(features.get(name))
        weight = CORE_WEIGHTS[name]
        rank = z.get(name, 0.0)
        out.append(
            {
                "key": name,
                "label": FACTOR_LABELS[name],
                "kind": FACTOR_KINDS[name],
                "value": value if math.isfinite(value) else None,
                "z": round(rank, 6),
                "weight": weight,
                "contrib": round(weight * rank, 6),
            }
        )
    penalty = high_vol_penalty(features)
    if penalty:
        dd = _finite(features.get("dd250"))
        out.append(
            {
                "key": "high_vol_penalty",
                "label": "高位高波惩罚",
                "kind": "pct",
                "value": dd if math.isfinite(dd) else None,
                "z": None,
                "weight": None,
                "contrib": round(-penalty, 6),
            }
        )
    split_row = penalty_factor_row(split, split_exposure)
    if split_row is not None:
        out.append(split_row)
    if bear_cleared is not None:
        note = bear_cleared.note
        if bear_exposure is not None:
            note = f"{note}；本 ETF 该行业暴露 {bear_exposure:.0%}"
        out.append(
            {
                "key": "split_bear_cleared",
                "label": "拆分降权（熊市清空）",
                "kind": "num",
                "value": None,
                "z": None,
                "weight": None,
                "contrib": 0.0,
                "note": (
                    "信号日 risk_condition=1 按规则清空拆分风险；"
                    f"原本命中：{note}；当日不扣分"
                ),
            }
        )
    if market_split is not None:
        out.append(market_split.factor_row())
    return out


def score_rows(
    rows: Sequence[dict[str, Any]],
    bars_by_code: dict[str, list[dict[str, Any]]],
    shares_by_code: dict[str, list[dict[str, Any]]],
    provider: macd_states.MacdStateProvider,
    signal: str,
    *,
    industries_by_code: Mapping[str, str] | None = None,
    boards_by_code: Mapping[str, str] | None = None,
    exposures_by_code: Mapping[str, Mapping[str, float]] | None = None,
    split_risk: DaySplitRisk | None = None,
    market_split: MarketSplitFactor | None = None,
) -> list[dict[str, Any]]:
    """截面评分: 6 因子秩变换后按固定符号加权, 返回按分降序的行(附 core_rank)。

    industries_by_code / boards_by_code / exposures_by_code 与 split_risk 提供拆分风险：
    行业主题 ETF 按多行业暴露（达到阈值、取最大暴露）命中扣 0.20；小宽基 ETF 命中
    关联行业固定扣 0.20；大宽基不参与。在基础分与高位高波惩罚之后扣除，因子明细
    追加行业拆分降权或宽基联动降权行。market_split 为预计算宏观拆分事实（T-1 最近行），
    追加全市场20日拆分ETF市场级因子行并扣市场级固定分；全市场同值不改同日相对名次。
    """
    desc = {
        r["code"]: describe(
            r,
            bars_by_code.get(r["code"], []),
            shares_by_code.get(r["code"], []),
            provider.day_series(r["code"]),
            signal,
        )
        for r in rows
    }
    z = {name: rank_z([desc[r["code"]][name] for r in rows]) for name in CORE_FEATURES}
    scored: list[dict[str, Any]] = []
    industry_lookup = industries_by_code or {}
    board_lookup = boards_by_code or {}
    exposure_lookup = exposures_by_code or {}
    for i, row in enumerate(rows):
        item = dict(row)
        code = str(row["code"])
        industry = industry_lookup.get(code)
        board = board_lookup.get(code)
        exposures = exposure_lookup.get(code) if exposures_by_code is not None else None
        active, matched_exposure = (
            split_risk.penalty_hit_detail(
                industry=industry,
                board=board,
                exposures=exposures,
            )
            if split_risk is not None
            else (None, None)
        )
        bear_active, bear_exposure = (
            split_risk.would_be_penalty_hit_detail(
                industry=industry,
                board=board,
                exposures=exposures,
            )
            if split_risk is not None and active is None and split_risk.bear_market
            else (None, None)
        )
        penalty = active.penalty if active is not None else 0.0
        market_penalty = market_split.penalty if market_split is not None else 0.0
        item["core_features"] = desc[row["code"]]
        item["core_factors"] = factor_rows(
            desc[row["code"]],
            {name: z[name][i] for name in CORE_FEATURES},
            active,
            matched_exposure,
            market_split,
            bear_active,
            bear_exposure,
        )
        item["core_score"] = round(
            sum(CORE_WEIGHTS[name] * z[name][i] for name in CORE_FEATURES)
            - high_vol_penalty(desc[row["code"]])
            - penalty
            - market_penalty,
            6,
        )
        item["industry"] = industry
        item["board"] = board
        item["split_kind"] = active.kind if active is not None else None
        item["split_industry"] = (
            active.industry
            if active is not None and active.kind == "industry"
            else None
        )
        item["split_exposure"] = matched_exposure
        item["split_penalty"] = penalty
        item["split_status"] = split_status_payload(
            split_risk,
            active,
            matched_exposure,
            bear_active,
            bear_exposure,
        )
        scored.append(item)
    scored.sort(key=lambda r: -r["core_score"])
    for rank, row in enumerate(scored, 1):
        row["core_rank"] = rank
    return scored
