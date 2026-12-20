"""按 ETF 代码分派各专属策略, 统一生成买卖点。

三槽位架构:
  STABLE 槽位 — 正式版(生产使用, 所有 ETF 都有)
  BAND   槽位 — 独立波段实验
  BETA   槽位 — 调试版(仅手动注册的 ETF 有; 候选升级, 必须回测优于正式版
               才值得发布, 否则连 Beta 都无存在价值)

页面「共振买卖点」与「组合回测」共用本入口, 保证两边买卖点一致。
本模块纯函数无 I/O; 所需数据由调用方注入:
  t_pct / m_pct — {date: {percentile}} 成交额/融资余额分位(部分策略需要)
  hs300_rows    — 510300 日线(A500 复用其买卖点)
  kc50_rows     — 588000 日线(588200 复用其买卖点)
"""

from __future__ import annotations

import math
from collections.abc import Callable

from base.analysis.strategy.a500 import A500_CODE, run_a500_strategy
from base.analysis.strategy.band import run_band_strategy
from base.analysis.strategy.chip import CHIP_CODE, run_chip_strategy
from base.analysis.strategy.div import DIV_CODE, run_div_strategy
from base.analysis.strategy.hs300 import HS300_CODE, run_hs300_strategy
from base.analysis.strategy.hs300_beta import run_hs300_beta_strategy
from base.analysis.strategy.kc import KC_CODE, run_kc_strategy
from base.analysis.strategy.kc50 import KC50_CODE, run_kc50_strategy
from base.analysis.strategy.kc_beta import run_kc_beta_strategy
from base.analysis.strategy.sc50 import SC50_CODE, run_sc50_strategy
from base.analysis.strategy.sh50 import SH50_CODE, run_sh50_strategy
from base.analysis.strategy.zz import ZZ_CODE, run_zz_strategy
from base.analysis.strategy.zz500_v2 import ZZ500_CODE, run_zz500_strategy_v2
from base.analysis.strategy.zz_beta import run_zz_beta_strategy

# ---- 通用多指标共振(无专属策略的 ETF) ----
SELL_PP = 80  # 卖出: 价格位置阈值
SELL_MP = 90  # 卖出: 融资余额分位阈值
MIN_HOLD = 10  # 卖出: 最短持有天数
VOL_LOOKBACK = 20  # 卖出阈值: 量比回看窗口
TRADE_START = "2024-10-08"
BUY_PP_MAX = 40  # 买入: 价格位置阈值
BUY_PP_EXTREME = 10  # 买入: 极低位阈值
SHARE_PROB_MIN = 65  # 买入: 份额净申购概率阈值
TP_COLD_MAX = 10  # 买入: 成交额极冷分位阈值
CP_HIGH_MIN = 50  # 买入: 综合概率阈值
BUY_PP_PANIC = 15  # 买入: 恐慌吸筹路径 pp 上限
# P5 恐慌吸筹: 极端低位+ACCUMULATE(无需等份额/概率确认, 后10日上涨69%)
# 案例: 510300 2026-03-23 pp5.5+ACCUMULATE+净申购8.3亿(旧式cp46.3<50漏买,
# 3-23买@4.430→4-29卖@4.821 +8.8%)


VOLUME_COEFFICIENT = 0.55  # 保持原规则，量比越高需要越多次出货确认
MIN_DISTRIBUTIONS = 2


def _buy_reason(row: dict, cold: bool) -> str:
    pp = row.get("price_position")
    if pp is None or row.get("trade_direction") != "ACCUMULATE":
        return ""
    if pp <= BUY_PP_MAX and (row.get("share_prob") or 0) >= SHARE_PROB_MIN:
        return "价格低位+份额净申购+吸筹"
    if pp <= BUY_PP_MAX and cold:
        return "价格低位+吸筹+成交额极冷"
    if pp <= BUY_PP_EXTREME and (row.get("composite_prob") or 0) > CP_HIGH_MIN:
        return "价格极低位+吸筹+概率>50%"
    return "恐慌吸筹: 极低位+吸筹信号" if pp <= BUY_PP_PANIC else ""


def _sell_threshold(rows: list[dict], i: int) -> int:
    prev = [r.get("volume") or 0 for r in rows[max(0, i - VOL_LOOKBACK) : i]]
    avg = sum(prev) / len(prev) if prev else 1
    ratio = (rows[i].get("volume") or 0) / avg if avg > 0 else 1.0
    return max(MIN_DISTRIBUTIONS, math.ceil(MIN_DISTRIBUTIONS + ratio * VOLUME_COEFFICIENT))


def _run_default(rows: list[dict], t_pct: dict, m_pct: dict) -> dict:
    """保留原共振买卖规则。当前出货日即使分位缺失也可能达到此前累计次数。"""
    code = rows[0].get("code", "") if rows else ""
    trades = []
    holding = False
    hold_days = dist_count = 0
    threshold = 1
    for i, row in enumerate(rows):
        d = row["date"]
        close = row.get("close_price")
        if (d not in t_pct and d not in m_pct) or close is None:
            continue
        if not holding:
            tp = t_pct.get(d, {}).get("percentile")
            cold = tp is not None and tp <= TP_COLD_MAX
            reason = _buy_reason(row, cold) if d >= TRADE_START else ""
            if reason:
                holding = True
                hold_days = dist_count = 0
                threshold = 1 if cold else _sell_threshold(rows, i)
                trades.append({"date": d, "action": "BUY", "price": close, "reason": reason})
            continue

        hold_days += 1
        if row.get("trade_direction") != "DISTRIBUTE":
            continue
        pp = row.get("price_position")
        mp = m_pct.get(d, {}).get("percentile")
        if pp is not None and pp >= SELL_PP and mp is not None and mp >= SELL_MP:
            dist_count += 1
        if hold_days >= MIN_HOLD and dist_count >= threshold:
            price_rank = f"{pp:.0f}%" if pp is not None else "缺失"
            margin_rank = f"{mp:.0f}%" if mp is not None else "缺失"
            reason = f"出货共振(第{dist_count}/{threshold}次出货确认)+价格{price_rank}+融资{margin_rank}分位"
            trades.append({"date": d, "action": "SELL", "price": close, "reason": reason})
            holding = False
    return {"code": code, "trades": trades}


def _inject_percentile(rows: list[dict], t_pct: dict, m_pct: dict) -> list[dict]:
    """浅拷贝行并注入成交额(_tp)/融资(_mp)分位, 不污染调用方数据。"""
    out = []
    for r in rows:
        copy = dict(r)
        copy["_tp"] = (t_pct or {}).get(r["date"], {}).get("percentile")
        copy["_mp"] = (m_pct or {}).get(r["date"], {}).get("percentile")
        out.append(copy)
    return out


# ---- 正式版槽位(生产使用): 每只 ETF 的生产算法 ----
# 未显式注册的 ETF 走 _run_default 通用多指标共振
# 仅在 compute_trades 注入一次分位，注册函数不再包装，以免空字典覆盖已有值。
STABLE_STRATEGIES: dict[str, Callable[..., dict]] = {
    KC_CODE: run_kc_strategy,
    # 中证1000 正式版 = zz.py 右侧量价记忆(2021 起全历史 + 验证期 + 缩量深底 + 热度顶, 2026-08-16 升级)
    ZZ_CODE: run_zz_strategy,
    DIV_CODE: run_div_strategy,
    SH50_CODE: run_sh50_strategy,
    SC50_CODE: run_sc50_strategy,
    # 科创50 正式版 = kc50.py 独立买卖点(不复用科创综指; 2020-12 起 +628.2%
    # vs 旧版复用综指日期 +117.7%, 2026-10-18 由 beta 升级; 需 _tp 注入)
    KC50_CODE: run_kc50_strategy,
    # 科创芯片 正式版 = 复用 588000 买卖点日期(2022-12 起 +726.2% vs 买入持有
    # +177.3%; 588200 与 588000 日收益 beta 1.18/相关 0.957; 需 kc50_rows)
    CHIP_CODE: run_chip_strategy,
    ZZ500_CODE: run_zz500_strategy_v2,
    # 沪深300 正式版 = hs300.py 牛熊分治(2019 起: 熊市绝望底/恐慌底/强承接底 +
    # 牛市四路径 + 顶部确认卖, 全历史 +440.3% vs 通用共振 +69.3%, 2026-08-17 升级)
    HS300_CODE: run_hs300_strategy,
    A500_CODE: run_a500_strategy,
}

# ---- Beta 槽位(调试版): 手动注册才有, 未注册的 ETF 无 Beta ----
# 新增 beta 步骤: 在此注册 → 回测对比 STABLE → 优于才考虑升级正式版
# ---- Band 槽位(波段策略, 独立版本) ----
# 512100 波段 = 高抛3指纹(S1高位涨3%/S2缩量反弹/S3破位) + 低吸3指纹
# (B1恐慌承接/B2中继回踩/B3右侧确认), 2026-08-20 上线, 2014起回测 +55.6%
BAND_STRATEGIES: dict[str, Callable[..., dict]] = {
    ZZ_CODE: run_band_strategy,
}


BETA_STRATEGIES: dict[str, Callable[..., dict]] = {
    # 沪深300 beta = 正式版规则 + 数据延伸至 2014-01-01 验证多轮牛熊
    HS300_CODE: run_hs300_beta_strategy,
    # 中证1000 beta = 正式版规则 + 数据延伸至 2014-10-17 验证多轮牛熊
    ZZ_CODE: run_zz_beta_strategy,
    # 科创综指 beta = 正式版 + 高位散户顶/加速赶顶/洗盘回买(2026-08-18 上线)
    KC_CODE: run_kc_beta_strategy,
}


def list_strategy_versions() -> dict[str, list[str]]:
    """返回 {code: [可用版本]} 供前端控制 正式/Beta/波段 切换。"""
    from base.config import ETFS

    out: dict[str, list[str]] = {}
    for code in ETFS:
        versions = ["stable"]
        if code in BETA_STRATEGIES:
            versions.append("beta")
        if code in BAND_STRATEGIES:
            versions.append("band")
        out[code] = versions
    return out


def compute_trades(
    code: str,
    rows: list[dict],
    *,
    t_pct: dict | None = None,
    m_pct: dict | None = None,
    hs300_rows: list[dict] | None = None,
    kc50_rows: list[dict] | None = None,
    version: str = "stable",
) -> dict:
    """生成与页面「共振买卖点」一致的交易信号。

    rows 必须为升序(由调用方从库里加载并排序)。
    version: "stable"(正式版) / "beta"(调试版)。
    beta 未注册的 ETF 回退到正式版(前端应隐藏 Beta 按钮)。
    """
    t_pct = t_pct or {}
    m_pct = m_pct or {}

    fn = None
    if version == "beta":
        fn = BETA_STRATEGIES.get(code)
    elif version == "band":
        fn = BAND_STRATEGIES.get(code)
    if fn is None:
        fn = STABLE_STRATEGIES.get(code)

    if fn is None:
        return _run_default(rows, t_pct, m_pct)
    # 分位注入型(zz/div/hs300-beta/kc50): 策略签名单参数 rows, 内部读 _tp/_mp, 统一注入
    if code in (ZZ_CODE, DIV_CODE, HS300_CODE, KC50_CODE):
        return fn(_inject_percentile(rows, t_pct, m_pct))
    # a500 需要 hs300_rows
    if code == A500_CODE:
        return fn(rows, _inject_percentile(hs300_rows or [], t_pct, m_pct))
    # chip 复用 588000 买卖点: 参考端要带 _tp 分位注入(kc50 的 P7 线上极冷底读它)
    if code == CHIP_CODE:
        ref = run_kc50_strategy(_inject_percentile(kc50_rows or [], t_pct, m_pct))
        return run_chip_strategy(rows, ref["trades"])
    return fn(rows)
