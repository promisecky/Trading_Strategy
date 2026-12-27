"""科创50持有期。冲高时观察破位，避免 2026-08-19 同日止损回买。
仅尾随卖出与当日原始观察冲突时重置成本锚点。
"""

from __future__ import annotations

from dataclasses import dataclass

STOP_LOSS_PCT = 5.0  # S1 硬止损(假底快速认错)
EXTREME_CHG = 15.0  # S2 加速涨幅(924 9-30 +19.95%)
EXTREME_VR = 4.0  # S2 加速量比(924 9-30 vr4.8)
EXTREME_BREAK_PCT = 3.0  # S2 回落确认(924 10-09)
OUTFLOW_SUM_MIN = 100.0  # S3 累计流出确认卖(85亿洗盘不卖, 110亿卖)
OUTFLOW_SD_MIN = 15.0  # S3 大流出(亿), 2 次确认才卖
TRAIL_PCT = 15.0  # S4 尾随(熊市; 三案例打架不可泛化)
TRAIL_BULL_PCT = 18.0  # S4 尾随(牛市): 波段内回调(26-01~03 -16%)
OUT_MIN = 10.0  # S-A 净赎回顶单日流出(亿)(4-27 -9.7洗盘拦; 2-26/4-04/8-22 真顶)
OUT_SP_MAX = 15.0  # S-A 承接消失(份额概率)
OUT_PP_MIN = 80.0  # S-A 高位
OUT_PROFIT_MIN = 18.0  # S-A 浮盈门槛(8-12 15.9%洗盘拦; 2-26/4-04/8-22 19~36%真顶放行)
TOUCH_DIV_MIN = -7.0  # S-B 触线 7% 内(22-08-05/11-04)
TOUCH_PROFIT_MIN = 15.0  # S-B 浮盈门槛(23-01 浮盈<15% 穿越)
TOUCH_CHG_MIN = 2.0  # S-B 放量上攻(6-13 缩量阴跌触线洗盘不卖)
TOUCH_VR_MIN = 1.3
LAG_PROFIT_MIN = 15.0  # S-D 浮盈门槛(24-03-20 +16.2%)
LAG_DAYS = 2  # S-D 距前高 N 日不新高
LAG_SP_MAX = 40.0  # S-D 承接弱(3-20 sp29; 6-13 sp56.7 洗盘拦)
DIVG_PROFIT_MIN = 15.0  # S-E 浮盈门槛(26-01-22 +20%)
DIVG_VR_MAX = 1.0  # S-E 缩量(8-15 chg1.4 被拦)
DIVG_OUTFLOW_3D = 20.0  # S-E 前3日累计流出(亿)(1-22 25.7亿; 6-30 12亿不足)
PANIC_SELL_CHG = 6.0  # S6 牛市暴跌离场: 单日跌>=6% 果断卖
TRAIL_MIN_HOLD = 3  # 尾随最短持有


REDEMPTION = -0.5
LAG_DISTANCE = -13.0
DIVERGENCE_DAYS = 3
MILD = 1.0


@dataclass
class TechPosition:
    cost: float
    high: float
    days: int = 0
    watch: float | None = None
    outflow: float = 0.0

    def _top(self, rows: list[dict], closes: list[float], i: int, bull: bool, div: float, ret: float) -> str:
        t = rows[i]
        pp, sp = t.get("price_position"), t.get("share_prob")
        sd = t.get("shares_delta_yi") or 0.0
        chg = t.get("change_pct") or 0.0
        vr = t.get("volume_ratio") or 0.0
        if (
            sd <= -OUT_MIN
            and sp is not None
            and sp <= OUT_SP_MAX
            and pp is not None
            and pp >= OUT_PP_MIN
            and ret >= OUT_PROFIT_MIN
            and i >= 2
            and all((v.get("shares_delta_yi") or 0) <= REDEMPTION for v in rows[i - 2 : i])
        ):
            return f"净赎回顶: 流出{sd:.0f}亿+sp{sp:.0f}"
        if (
            not bull
            and div >= TOUCH_DIV_MIN
            and ret >= TOUCH_PROFIT_MIN
            and TOUCH_CHG_MIN <= chg < EXTREME_CHG
            and TOUCH_VR_MIN <= vr < EXTREME_VR
        ):
            return f"反弹触线: 距线{div:+.1f}%+浮盈{ret:.0f}%"
        if (
            not bull
            and ret >= LAG_PROFIT_MIN
            and sp is not None
            and sp <= LAG_SP_MAX
            and self.days > LAG_DAYS
            and closes[i] < self.high
            and vr < MILD
            and div >= LAG_DISTANCE
            and i >= LAG_DAYS
            and closes[i] < max(closes[i - LAG_DAYS : i])
        ):
            return f"温和滞涨顶: 浮盈{ret:.0f}%+缩量"
        if (
            ret >= DIVG_PROFIT_MIN
            and closes[i] >= self.high
            and vr < DIVG_VR_MAX
            and chg <= MILD
            and i >= DIVERGENCE_DAYS
            and sum(v.get("shares_delta_yi") or 0 for v in rows[i + 1 - DIVERGENCE_DAYS : i + 1]) <= -DIVG_OUTFLOW_3D
        ):
            return f"缩量新高背离: 浮盈{ret:.0f}%+前3日流出"
        return ""

    def exit(self, rows: list[dict], closes: list[float], i: int, bull: bool, div: float, candidate: bool) -> str:
        self.days += 1
        close = closes[i]
        self.high = max(self.high, close)
        t = rows[i]
        chg = t.get("change_pct") or 0.0
        sd = t.get("shares_delta_yi") or 0.0
        vr = t.get("volume_ratio") or 0.0
        ret = (close / self.cost - 1) * 100 if self.cost else 0.0
        reason = self._top(rows, closes, i, bull, div, ret)
        if not reason and ret <= -STOP_LOSS_PCT:
            return f"接刀止损(收盘{ret:.1f}%)"
        if bull and chg <= -PANIC_SELL_CHG:
            return f"牛市暴跌离场: 跌{chg:.1f}%"
        if chg >= EXTREME_CHG or vr >= EXTREME_VR:
            self.watch = max(self.watch or 0.0, close)
        elif self.watch is not None:
            self.watch = max(self.watch, close)
            if close <= self.watch * (1 - EXTREME_BREAK_PCT / 100):
                return f"加速赶顶回落确认: 峰{self.watch:.3f}+收盘{close:.3f}"
        if reason:
            return reason
        if t.get("trade_direction") == "DISTRIBUTE" and sd <= -OUTFLOW_SD_MIN:
            self.outflow += -sd
            if self.outflow >= OUTFLOW_SUM_MIN:
                return f"顶部大流出: 累计{self.outflow:.0f}亿+pp{t.get('price_position'):.0f}"
        trail = TRAIL_BULL_PCT if bull else TRAIL_PCT
        if self.days >= TRAIL_MIN_HOLD and close <= self.high * (1 - trail / 100):
            if not candidate:
                return f"尾随止盈: 峰{self.high:.3f}+收盘{close:.3f}"
            self.days, self.high, self.cost, self.outflow, self.watch = 0, close, close, 0.0, None
        return ""
