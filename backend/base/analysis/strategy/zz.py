"""中证1000 (512100) 右侧量价记忆策略。[正式版 — 2026-08-16 由 Beta 升级 +288.8% vs 旧版 +190.8%; 2026-08-17 延伸至 2019 起全历史链式 +643.3%]

核心认知: 暴跌集群特征明显(连续5-9个ACCUMULATE密集出现), 左侧抄底会在
集群中段入场继续承压5-10%, 需等集群结束+反弹确认后右侧入场。

历史教训(每条规则至少一个案例):
  2026-07-27 买入日份额基准被抬高致"巨量流出"误卖 — 份额基准改用买入前
  60日最低份额(吸筹周期起点); 2026-08-12 震仓(-6亿)后价格创新高 —
  回撤过半需叠加价格破位确认(收盘跌破近5日最低)
  2020-02-03 疫情底单日-10.4%跌停量比失真(vr0.85)方向漏判 — 恐慌底不限
  td/vr; 2020-03-23 全球股灾底缩量急跌td全NEUTRAL — 急跌末端企稳路径
  2019-02-18 春季主升加速赶顶卖飞+15% — 加速赶顶立即卖仅熊市(ma250下行)
  2023-04-25 阴跌陷阱/2023-09-22 — 验证期第10日一次性检查: 涨幅达标(牛市
  0%/熊市3%)或份额>=5%锁定, 否则立即认错; 2020-03-23 第10日+5.1%锁定

算法: 恐慌底(跌>=7%+pp<=20) → 暴跌集群右侧确认 → 缩量深底(pp<=12+回撤
>=25%+融资<=30分位) → 急跌末端(跌>=4.5%+pp<=30+20日跌>=12%) → 单日恐慌
/低位吸筹/极冷吸筹/反弹确认; 卖出: DISTRIBUTE集群(加速赶顶仅熊市立即卖,
否则顶部观察) + 巨量流出 + 热度顶 + 缩量深底尾随 + 底部失败守卫。
  2019 起全历史: 2019-06 +19.4% / 2020-03 +36.0% / 2020-09 +8.8% /
  2022-04 +28.9% / 2022-10 +16.1% / 2024-06 +26.1% / 2025-04 +33.1% /
  2026-03 +17.6%
"""

from __future__ import annotations

from base.analysis.strategy.metrics import calc_round_metrics
from base.analysis.strategy.zz_helpers import (
    _count_crash_accum,
    _dd_from_high,
    _recent_accum,
    is_panic_bottom,
    is_quiet_deep,
    is_rapid_end,
    phase2_reversal,
)
from base.analysis.strategy.zz_params import *
from base.analysis.strategy.zz_position import SmallPosition

ZZ_CODE = "512100"
CLUSTER_DAYS, CLUSTER_COUNT = 10, 2
CRASH, LOW, INFLOW, COLD = -5, 25, 50, 10
REBOUND, REBOUND_PP = 0.93, 30
YEAR, MONTH, MIN_ROWS = 250, 20, 30


def _entry(rows: list[dict], closes: list[float], i: int, waiting: bool, last: float | None) -> tuple[str, bool]:
    row = rows[i]
    pp, td = row.get("price_position"), row.get("trade_direction")
    sp, tp = row.get("share_prob"), row.get("_tp")
    vr, chg = row.get("volume_ratio") or 0, row.get("change_pct") or 0
    reason = f"恐慌底: 单日跌{chg:.1f}%+pp{pp:.0f}" if is_panic_bottom(chg, pp) else ""
    if not waiting:
        accum = td == "ACCUMULATE" and vr >= BUY_VOL_MIN
        if accum and chg <= CRASH:
            reason = f"暴跌抄底: 跌{chg:.1f}%+pp{pp:.0f}"
        elif _count_crash_accum(rows, i, CLUSTER_DAYS) >= CLUSTER_COUNT:
            waiting = True
        elif accum and pp is not None and pp <= LOW:
            if sp is not None and sp >= INFLOW:
                reason = f"低位吸筹: pp{pp:.0f}+sp{sp:.0f}"
            elif tp is not None and tp <= COLD:
                reason = f"极冷吸筹: pp{pp:.0f}+成交额{tp:.0f}分位"
        elif (
            accum
            and last is not None
            and closes[i] < last * REBOUND
            and chg > 0
            and pp is not None
            and pp <= REBOUND_PP
        ):
            reason = f"反弹确认: 跌超7%后企稳 pp{pp:.0f}"
    if waiting:
        action, text, waiting = phase2_reversal(rows, i, pp, td, vr, chg, waiting)
        return (text if action else reason), waiting
    if not reason:
        mp = row.get("_mp")
        recent = _recent_accum(rows, i, QUIET_NO_ACCUM_DAYS)
        dd = _dd_from_high(closes, i, YEAR)
        short = _dd_from_high(closes, i, MONTH)
        if is_quiet_deep(pp, mp, dd, recent):
            reason = f"缩量深底: pp{pp:.0f}+融资{mp:.0f}分位+回撤{dd:.0f}%"
        elif is_rapid_end(chg, pp, short, recent):
            reason = f"急跌末端: 跌{chg:.1f}%+pp{pp:.0f}+20日{short:.0f}%"
    return reason, waiting


def run_zz_strategy(rows: list[dict], trade_start: str | None = None) -> dict:
    """保持原信号的观察期，与组合许可分开。"""
    if len(rows) < MIN_ROWS:
        return {"code": ZZ_CODE, "trades": [], "metrics": {}, "holding": False}
    closes = [row.get("close_price") or 0.0 for row in rows]
    pos: SmallPosition | None = None
    waiting = False
    last: float | None = None
    trades = []
    for i, row in enumerate(rows):
        d = row["date"]
        if d < (trade_start or TRADE_START):
            continue
        if pos:
            reason = pos.exit(rows, closes, i)
            if not reason:
                continue
            last = closes[i]
            pos = None
            side = "SELL"
        else:
            reason, waiting = _entry(rows, closes, i, waiting, last)
            if not reason:
                continue
            pos = SmallPosition.open(rows, i, reason)
            waiting = False
            reason += f" [阈值{pos.threshold}]"
            side = "BUY"
        trades.append({"date": d, "action": side, "price": closes[i], "reason": reason})
    metrics = calc_round_metrics(trades, closes[-1], float(pos is not None))
    return {"code": ZZ_CODE, "trades": trades, "metrics": metrics, "holding": pos is not None}
