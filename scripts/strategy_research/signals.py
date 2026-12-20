"""按冻结快照重放正式版和分组实验。只供同目录入口使用。"""

from __future__ import annotations

from math import isfinite

from base.analysis.strategy.div import run_div_strategy
from base.analysis.strategy.hs300 import run_hs300_strategy
from base.analysis.strategy.reference import map_reference
from base.analysis.strategy.router import compute_trades
from portfolio.analysis.research.observations import signal_rows
from portfolio.analysis.research.ranks import audit_ranks
from portfolio.analysis.research.trend import (
    CHANNEL,
    DAILY_ONLY,
    ENTRY_GATE,
    EXIT_GATE,
    FIXED_HALF,
    RECLAIM,
    SOFT,
    trend_signals,
    volatility_entries,
)

# 冻结分组，不根据回测盈利情况重新挑选标的。
DEDICATED = ("510300", "510050", "510500", "512100", "515080", "588000", "589680", "159780", "159352", "588200")
GENERAL = ("159781", "563300", "515880", "159740", "512400", "510150", "159842")
CODES = DEDICATED + GENERAL
LEGACY = "legacy"
CORRECTED = "corrected"
HYBRID = "hybrid"
DAILY = "daily"
ALL_TREND = "all_trend"
HOLD = "hold"
VOL_TARGETS = {"vol15": 0.15, "vol20": 0.20, "vol25": 0.25}  # 沿用前轮研究的三档预算，不按标的优化
SIZED = "sized"
SIZED_TARGETS = {"sized15": VOL_TARGETS["vol15"], SIZED: VOL_TARGETS["vol20"], "sized25": VOL_TARGETS["vol25"]}
# 使用和波动率方案相同的预热、相同的买卖日期，固定近似等平均敞口作对照。
CONSTANTS = {"warm": 1.0, "fixed75": 0.75, "fixed50": 0.5}
STRATEGIES = (
    LEGACY,
    CORRECTED,
    HYBRID,
    DAILY,
    ALL_TREND,
    HOLD,
    FIXED_HALF,
    SOFT,
    ENTRY_GATE,
    EXIT_GATE,
    RECLAIM,
    *VOL_TARGETS,
    *SIZED_TARGETS,
    *CONSTANTS,
)
BREAKOUT_MODES = {
    DAILY: DAILY_ONLY,
    HYBRID: CHANNEL,
    FIXED_HALF: FIXED_HALF,
    SOFT: SOFT,
    ENTRY_GATE: ENTRY_GATE,
    EXIT_GATE: EXIT_GATE,
    RECLAIM: RECLAIM,
}


class Signals:
    """仅将已知行情送入策略。lag=1 使用前一交易日份额及融资分位，成交额当日可用。"""

    def __init__(self, data: dict, lag: int = 0, bound: float | None = None) -> None:
        market = data["market"]
        self.dates = [m["date"] for m in market]
        if not self.dates or self.dates != sorted(set(self.dates)) or lag not in (0, 1):
            raise ValueError("交易日历或滞后设置异常")
        if set(data["bars"]) != set(CODES) or data["schema"] != 2:
            raise ValueError("快照标的或版本不符")
        self.rank_checks = audit_ranks(data["ranks"], market)
        for m in market:
            if any(not isfinite(m[k]) or m[k] <= 0 for k in ("open", "close")):
                raise ValueError("指数行情异常")
            if any(m[k] is None or not 0 <= m[k] <= 100 for k in ("tp", "mp")):
                raise ValueError("市场分位缺失或越界")
        index = dict(zip(self.dates, market))
        self.tp = {m["date"]: {"percentile": m["tp"]} for m in market}
        self.mp = {d: {"percentile": m["mp"]} for d, m in zip(self.dates[lag:], market)}
        self.rows = {c: signal_rows(c, data["bars"][c], index, lag, bound if c in GENERAL else None) for c in CODES}
        self.stable = {c: self._stable(c) for c in CODES}

    def _stable(self, code: str) -> list[dict]:
        return compute_trades(
            code,
            self.rows[code],
            t_pct=self.tp,
            m_pct=self.mp,
            hs300_rows=self.rows["510300"],
            kc50_rows=self.rows["588000"],
        )["trades"]

    def generate(self, code: str, model: str) -> list[dict]:
        if model not in STRATEGIES:
            raise ValueError("未知实验")
        bars = self.rows[code]
        if model == HOLD:
            return []
        if model in SIZED_TARGETS or model in CONSTANTS:
            ref = self.stable[code] if code in DEDICATED else None
            orders = volatility_entries(bars, SIZED_TARGETS.get(model, VOL_TARGETS["vol20"]), ref)
            if model in CONSTANTS:
                for order in orders:
                    if order["action"] == "BUY":
                        order["weight"] = CONSTANTS[model]
            return orders
        if code in GENERAL and model in VOL_TARGETS:
            return volatility_entries(bars, VOL_TARGETS[model])
        if model == ALL_TREND or (code in GENERAL and model in BREAKOUT_MODES):
            return trend_signals(bars, mode=BREAKOUT_MODES.get(model, CHANNEL))
        if model == LEGACY:
            if code == "159352":
                ref = run_hs300_strategy(self.rows["510300"])["trades"]
                return map_reference(code, bars, ref, "旧版沪深300未注入分位")["trades"]
            if code == "515080":
                return run_div_strategy(bars)["trades"]
        return self.stable[code]
