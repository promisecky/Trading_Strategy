"""科创50 (588000) — 独立买卖点(不复用科创综指)。[2026-10-18 由 beta 升级, 旧版复用综指日期仅 +117.7%; 9 组拟合+三处优化+反棘轮, 2020-12 起实测 +628.2%(15轮/胜66.7%/在场33.9%)]
核心: 买点 = 价格低位 + 机构净申购(sd>0, 9 组无一例外); 顶两类 — 净赎回顶(连续3日
流出+sp<=15+浮盈>=18%)与净申购顶(散户接盘力竭: 放量触线/加速赶顶/暴跌离场);
单日流出多为波段内洗盘, 需连续+浮盈双确认。买入(全 sd>0): P1 恐慌 / P3 熊市深回撤 /
P4 牛市回调 / P5 放量大阳(924式) / P6 熊市回调 / P7 线上极冷(不依赖牛熊判定)。
卖出: S1 止损 -> S-A 净赎回顶 -> S-B 放量触线 -> S-D 滞涨顶 -> S-E 缩量新高背离 ->
S6 暴跌 -> S2 加速赶顶观察 -> S3 累计流出100亿 -> S4 尾随兜底(与买入冲突时买入优先);
硬规则"卖出当根K线不得买回": 同日止损+买回使 S1 只下调锚点从不减仓(26-08-19/09-04/10-08/10-14 四次, 权益回撤 -24.3%→-17.1%); 迭代备忘: 顶背离/浮盈分档/13%尾随过拟合撤回, 尾随不可泛化仅兜底。"""

from __future__ import annotations

from base.analysis.strategy.kc50_position import TechPosition
from base.analysis.strategy.metrics import calc_round_metrics

KC50_CODE = "588000"
TRADE_START = "2020-12-11"  # 数据首日

PANIC_CHG_MIN = 6.0  # P1 恐慌底单日跌幅下限(%)
PANIC_PP_MAX = 20.0  # P1 恐慌底 pp 上限
BEAR_DD_MIN = 38.0  # P3 距250日高回撤下限(10-10 -38.4 真底; 9-30 -35.5 拦)
BEAR_MA60_SLOPE_MIN = -5.0  # P3 跌速门槛(22-04 -8.5% 接刀死)
BEAR_PP_MAX = 20.0  # P3 pp 上限
BULL_PP_MAX = 35.0  # P4 pp 上限(25-11-21 pp29.6)
BULL_SP_MIN = 50.0  # P4 份额下限(25-01-06 sp55.7)
BULL_DD60_MIN = 8.0  # P4 距60日高下限(22-01-19 拦)
BULL_CHG_MIN = 3.0  # P4 跌幅下限(25-11-21 -3.2%)
BULL_CHG_MAX = 6.0  # P4 当日跌幅上限(恐慌日让位 P1: 2026-07-28 不买等 07-30)
SNAP_VR_MIN = 2.0  # P5 放量大阳(924 前夜 vr2.09)
SNAP_SP_MIN = 50.0  # P5 份额下限
SNAP_CHG_MIN = 3.0  # P5 当日涨幅下限
ONLINE_TP_MAX = 10.0  # 成交额极冷
ONLINE_PP_MAX = 35.0
ONLINE_DD60_MIN = 8.0  # 距60日高回撤下限
ONLINE_CHG_MAX = 6.0  # 恐慌日让位 P1(26-07-28 不买)
ONLINE_PREV_CHG_MIN = -3.0  # 前一日非暴跌(暴跌次日不接)
BEAR_RB_PP_LO = 15.0
BEAR_RB_PP_HI = 30.0
BEAR_RB_DIV_MIN = 18.0  # 距 ma250 浅回撤下限
BEAR_RB_SD_MIN = 5.0  # 申购下限(12-22 5.3亿; 阴跌年 2~3亿接刀全拦)
BEAR_RB_DD_MIN = 10.0  # 距250日高回撤下限


def _ma(closes: list[float], window: int, idx: int) -> float | None:
    if idx < window - 1:
        return None
    return sum(closes[idx - window + 1 : idx + 1]) / window


def _dd_from_high(closes: list[float], idx: int, window: int = 250) -> float:
    lo = max(0, idx + 1 - window)
    hi = max(closes[lo : idx + 1])
    return (closes[idx] / hi - 1) * 100 if hi > 0 else 0.0


def _buy_signal(
    rows: list[dict],
    closes: list[float],
    i: int,
    bull: bool,
    dd250: float,
    ma60_slope: float | None,
    warmup_done: bool,
    div: float = 0.0,
    panic: bool | None = None,
) -> tuple[str | None, str]:
    if not warmup_done:
        return None, ""
    row = rows[i]
    pp = row.get("price_position")
    sp = row.get("share_prob")
    chg = row.get("change_pct") or 0
    sd_yi = row.get("shares_delta_yi") or 0
    if sd_yi <= 0:
        return None, ""
    if (chg <= -PANIC_CHG_MIN if panic is None else panic) and pp is not None and pp <= PANIC_PP_MAX:
        return "BUY", f"恐慌底: 跌{chg:.1f}%+pp{pp:.0f}"
    if (
        not bull
        and dd250 <= -BEAR_DD_MIN
        and ma60_slope is not None
        and ma60_slope >= BEAR_MA60_SLOPE_MIN
        and pp is not None
        and pp <= BEAR_PP_MAX
    ):
        return "BUY", f"熊市深回撤底: 距高{dd250:.0f}%+pp{pp:.0f}+申购{sd_yi:.0f}亿"
    if (
        bull
        and pp is not None
        and pp <= BULL_PP_MAX
        and sp is not None
        and sp >= BULL_SP_MIN
        and chg <= -BULL_CHG_MIN
        and chg > -BULL_CHG_MAX
        and _dd_from_high(closes, i, 60) <= -BULL_DD60_MIN
    ):
        return "BUY", f"牛市回调底: 跌{chg:.1f}%+pp{pp:.0f}+sp{sp:.0f}"
    return _recovery(rows, closes, i, bull, div, dd250, ma60_slope)


def _recovery(
    rows: list[dict], closes: list[float], i: int, bull: bool, div: float, dd250: float, ma60_slope: float | None
) -> tuple[str | None, str]:
    row = rows[i]
    pp, td, sp = row.get("price_position"), row.get("trade_direction"), row.get("share_prob")
    vr, chg = row.get("volume_ratio") or 0, row.get("change_pct") or 0
    sd_yi, tp = row.get("shares_delta_yi") or 0, row.get("_tp")
    if (
        not bull
        and pp is not None
        and BEAR_RB_PP_LO <= pp <= BEAR_RB_PP_HI
        and div >= -BEAR_RB_DIV_MIN
        and sd_yi >= BEAR_RB_SD_MIN
        and dd250 <= -BEAR_RB_DD_MIN
        and ma60_slope is not None
        and ma60_slope >= -3.0
    ):
        return "BUY", f"熊市回调底: pp{pp:.0f}+距线{div:.0f}%+申购{sd_yi:.0f}亿"
    if (
        not bull
        and vr >= SNAP_VR_MIN
        and sp is not None
        and sp >= SNAP_SP_MIN
        and chg >= SNAP_CHG_MIN
        and td == "ACCUMULATE"
    ):
        return "BUY", f"放量大阳底: 涨{chg:.1f}%+vr{vr:.1f}+sp{sp:.0f}"
    if (
        div > 0
        and tp is not None
        and tp <= ONLINE_TP_MAX
        and pp is not None
        and pp <= ONLINE_PP_MAX
        and _dd_from_high(closes, i, 60) <= -ONLINE_DD60_MIN
        and chg > -ONLINE_CHG_MAX
        and (rows[i - 1].get("change_pct") or 0) > ONLINE_PREV_CHG_MIN
    ):
        return "BUY", f"线上极冷底: pp{pp:.0f}+成交额{tp:.0f}分位+申购{sd_yi:.0f}亿"
    return None, ""


LONG, MEDIUM, SLOPE, MIN_ROWS = 250, 60, 20, 30


def evaluate_kc50(
    rows: list[dict], panic_days: set[str] | None = None, permission: set[str] | None = None
) -> tuple[dict, dict[str, str]]:
    """独立记录每日观察，入场许可只作用于空仓，不改变已有持仓的退出判断。"""
    closes = [r.get("close_price") or 0.0 for r in rows]
    observations: dict[str, str] = {}
    trades: list[dict] = []
    position: TechPosition | None = None
    for i, row in enumerate(rows):
        d = row["date"]
        if d < TRADE_START or len(rows) < MIN_ROWS:
            continue
        close = closes[i]
        ma = _ma(closes, LONG, i)
        prior = _ma(closes, LONG, max(0, i - SLOPE))
        medium = _ma(closes, MEDIUM, i)
        old = _ma(closes, MEDIUM, max(0, i - SLOPE))
        slope = (medium / old - 1) * 100 if medium and old else None
        bull = ma is not None and prior is not None and ma > prior
        div = (close / ma - 1) * 100 if ma else 0.0
        panic = d in panic_days if panic_days is not None else None
        op, reason = _buy_signal(
            rows, closes, i, bull, _dd_from_high(closes, i, LONG), slope, prior is not None, div, panic
        )
        if op == "BUY":
            observations[d] = reason
        if position:
            reason = position.exit(rows, closes, i, bull, div, op == "BUY")
            if not reason:
                continue
            op = "SELL"
            position = None
        elif op == "BUY" and (permission is None or d in permission):
            position = TechPosition(close, close)
        else:
            continue
        trades.append({"date": d, "action": op, "price": close, "reason": reason})
    metrics = calc_round_metrics(trades, closes[-1], float(position is not None)) if len(rows) >= MIN_ROWS else {}
    return {"code": KC50_CODE, "trades": trades, "metrics": metrics, "holding": position is not None}, observations


def run_kc50_strategy(rows: list[dict]) -> dict:
    return evaluate_kc50(rows)[0]
