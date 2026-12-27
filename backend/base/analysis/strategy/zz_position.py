"""中证1000持有期。2023 年阴跌需验证成本，2026 年震仓需资金与价格双确认。
原始观察和额外获准买点分别持有独立状态，不共享卖出锚点。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from base.analysis.strategy.zz_helpers import (
    _ma250_slope,
    extreme_bear_only,
    is_hot_top,
    is_quiet_trail,
    massive_outflow_confirmed,
    watch_break,
)
from base.analysis.strategy.zz_params import *

MIN_DIST = 2
VOLUME_FACTOR = 0.55


@dataclass
class SmallPosition:
    entry: float
    shares: float | None
    base: float | None
    peak: float | None
    quiet: bool
    high: float
    threshold: int
    days: int = 0
    sinking: int = 0
    locked: bool = False
    count: int = 0
    watch: float | None = None

    @classmethod
    def open(cls, rows: list[dict], i: int, reason: str) -> SmallPosition:
        row = rows[i]
        price = row.get("close_price") or 0.0
        current = row.get("shares_yi")
        base = min(
            (v for t in rows[max(0, i - BASE_LOOKBACK) : i] if (v := t.get("shares_yi")) is not None), default=None
        )
        vols = [t.get("volume") or 0 for t in rows[max(0, i - VOL_LOOKBACK) : i]]
        mean = sum(vols) / len(vols) if vols else 1.0
        ratio = (row.get("volume") or 0) / mean if mean > 0 else 1.0
        trigger = max(MIN_DIST, math.ceil(MIN_DIST + ratio * VOLUME_FACTOR))
        return cls(price, current, base, current, reason.startswith("缩量深底"), price, trigger)

    def _verify(self, closes: list[float], i: int, current: float | None) -> str:
        day = QUIET_VERIFY_START if self.quiet else VERIFY_START_DAY
        if self.days != day or self.locked:
            return ""
        ret = (closes[i] / self.entry - 1) * 100 if self.entry else 0.0
        gain = (current / self.shares - 1) * 100 if current is not None and self.shares and self.shares > 0 else 0.0
        minimum = VERIFY_BEAR_ESCAPE_PCT if _ma250_slope(closes, i) < BEAR_MA250_SLOPE else VERIFY_ESCAPE_PCT
        self.locked = ret >= minimum or gain >= VERIFY_SHARES_PCT
        return "" if self.locked else f"买入未验证: 第{self.days}日累计{ret:+.1f}%+份额{gain:+.1f}%未承接"

    def exit(self, rows: list[dict], closes: list[float], i: int) -> str:
        row, px = rows[i], closes[i]
        pp, cur = row.get("price_position"), row.get("shares_yi")
        vr, sd = row.get("volume_ratio") or 0, row.get("shares_delta_yi") or 0
        self.days += 1
        self.sinking = self.sinking + 1 if px < self.entry * (1 - UNDERWATER_PCT / 100) else 0
        if cur is not None and (self.peak is None or cur > self.peak):
            self.peak = cur
        reason = self._verify(closes, i, cur)
        if (
            not reason
            and self.days > HOT_BREAK_DAYS
            and is_hot_top(pp, row.get("_tp"), closes, i, _ma250_slope(closes, i))
        ):
            reason = f"熊市热度顶: pp{pp:.0f}+成交额{row.get('_tp'):.0f}分位破5日低"
        if self.quiet:
            self.high = max(self.high, px)
            if is_quiet_trail(px, self.high, self.days, MIN_HOLD):
                reason = f"缩量深底尾随: 峰{self.high:.3f}+收盘{px:.3f}回撤10%"
        out = massive_outflow_confirmed(rows, i, sd, cur, self.base, self.peak, self.count, px)
        dist = row.get("trade_direction") == "DISTRIBUTE"
        if dist and pp is not None and pp >= SELL_PP_MIN and vr >= SELL_VR_MIN:
            self.count += 1
        if self.days < MIN_HOLD:
            return reason
        if self.sinking >= UNDERWATER_DAYS:
            return f"底部失败: 连续{UNDERWATER_DAYS}日浮亏超{UNDERWATER_PCT}%"
        if out:
            return f"巨量流出: {sd:.0f}亿+净流入回撤+pp{pp:.0f}"
        if dist and self.count >= self.threshold and self.watch is None:
            if extreme_bear_only(row.get("change_pct") or 0, vr, _ma250_slope(closes, i)):
                return f"出货确认+加速赶顶({self.count}/{self.threshold})+pp{pp:.0f}+vr{vr:.1f}"
            self.watch = px
        elif self.watch is not None:
            self.watch = max(self.watch, px)
            if watch_break(rows, i, px, self.watch, pp):
                return f"顶部破位: 高点{self.watch:.3f}+收盘{px:.3f}+pp{pp:.0f}"
        return reason
