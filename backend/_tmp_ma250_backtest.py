"""实验专用(非生产): MA250 跌破策略回测引擎。

第一性原理与防前视约定:
  1. 信号在 bar t 收盘后计算, 只允许使用 ≤t 的数据(均线/峰值/持仓天数);
  2. 成交时点默认 t+1 开盘(实盘可执行), 另提供 t 收盘(乐观上界)与 t+1 收盘(保守);
     止损/止盈/移动止损另提供 intraday 模式(真实挂单: 跳空穿越则按开盘价成交,
     同日多空双向都触及时按**不利的一侧**成交 — 保守约定);
  3. A 股 ETF T+1: 买入当日不可卖, 故出场条件只在 i > entry_bar 的 bar 上评估;
  4. 空仓期现金按 cash_rate 计息(默认 0, 变体 1.5%/年);
  5. 成本按单边比例 cost 计(佣金+滑点), 默认 0.03%;
  6. 序列用自建全收益(TR)口径: 分红按除息日前收盘再投资, 与中证全收益指数一致;
     可选 signal_on="raw" 用原始价定信号(检验"看图口径"差异);
  7. 期末未平仓按最后收盘价强制平掉(原因标 END_OF_DATA), 便于统一口径统计。

内置自检(self_test): 截断数据不改变历史成交(无未来函数)、均线定义复核、
T+1 不被违反、零成本+永不卖出 == 买入持有、时间止损持仓天数正确。
"""

from __future__ import annotations

from _tmp_ma250_model import (
    DIR,
    LEVEL_RULES,
    RF,
    TRADING_DAYS,
    Cfg,
    Result,
    Trade,
    _cal_days,
    align_signal,
    load_canon,
    ma_series,
)
from _tmp_ma250_run import run


def self_test() -> list[str]:
    errs: list[str] = []
    bars = load_canon()["H00151"]["bars"]
    closes = [b["close"] for b in bars]

    # 1) 均线定义与暖机期
    ma = ma_series(closes, 250)
    for i in (249, 500, 1000, len(closes) - 1):
        ref = sum(closes[i - 249 : i + 1]) / 250
        if ma[i] is None or abs(ma[i] - ref) > 1e-9:
            errs.append(f"均线定义不符 i={i}")
    if any(x is not None for x in ma[:249]):
        errs.append("暖机期出现非 None 均线(前视风险)")

    cfg = Cfg(exit_rule="ma_cross_up", cost=0.0)
    full = run("H00151", bars, cfg)
    if not full.trades:
        errs.append("基线配置未产生任何交易")

    # 2) 无未来函数: 截断数据后历史成交必须完全一致
    for k in (1200, 2600, len(bars) - 50):
        part = run("H00151", bars[:k], cfg)
        ft = [
            (t.entry_date, t.exit_date, round(t.gross, 10))
            for t in full.trades
            if t.entry_i < k and 0 <= t.exit_i < k - 1
        ]
        pt = [
            (t.entry_date, t.exit_date, round(t.gross, 10))
            for t in part.trades
            if t.exit_i >= 0 and t.reason != "END_OF_DATA" and t.exit_i < k - 1
        ]
        if ft != pt:
            errs.append(f"截断 k={k}: 历史成交不一致 全量{len(ft)}笔 vs 截断{len(pt)}笔")

    # 3) T+1
    for t in full.trades:
        if t.exit_i >= 0 and t.exit_i <= t.entry_i:
            errs.append(f"违反 T+1: {t.entry_date} 买 / {t.exit_date} 卖")

    # 4) 零成本 + 永不卖出 ⇒ 等价于首笔入场后买入持有(收盘口径)
    r2 = run("H00151", bars, Cfg(exit_rule="never", cost=0.0))
    if r2.trades:
        t0 = r2.trades[0]
        j = t0.entry_i - r2.first_signal_i
        got = r2.equity[-1] / r2.equity[j] - 1
        ref = bars[-1]["close"] / bars[t0.entry_i]["close"] - 1
        if abs(got - ref) > 1e-9:
            errs.append(f"零成本恒等式不符: 引擎 {got:.9f} vs 手算 {ref:.9f}")

    # 5) 时间止损持仓天数
    r3 = run("H00151", bars, Cfg(exit_rule="time", max_hold=5, cost=0.0))
    for t in r3.trades:
        if t.reason.startswith("time") and t.exit_i - t.entry_i != 6:
            errs.append(f"time>5d 持仓 {t.exit_i - t.entry_i} 根(应为 6: 信号在第5根收盘, 次日开盘成交)")

    # 6) intraday 成交价必须在当日 [low, high] 区间内(不能凭空成交)
    r4 = run("H00151", bars, Cfg(exit_rule="trail", trail=0.05, exit_timing="intraday", cost=0.0))
    for t in r4.trades:
        if t.exit_i >= 0 and t.reason != "END_OF_DATA":
            bb = bars[t.exit_i]
            if not (bb["low"] * 0.9999 <= t.exit_px <= bb["high"] * 1.0001):
                errs.append(f"intraday 成交价越界 {t.exit_date}: {t.exit_px} ∉ [{bb['low']}, {bb['high']}]")

    # 7) 成本单调性: 成本越高, 终值越低
    prev = None
    for c in (0.0, 0.0003, 0.001, 0.003):
        v = run("H00151", bars, Cfg(exit_rule="ma_cross_up", cost=c)).equity[-1]
        if prev is not None and v > prev + 1e-12:
            errs.append(f"成本 {c} 终值 {v:.6f} 反而高于更低成本 {prev:.6f}")
        prev = v

    # 8) 暴露率口径: 首笔入场后“永不卖”应全程持仓; 时间止损应显著低于 100%
    r8 = run("H00151", bars, Cfg(exit_rule="never", cost=0.0))
    m8 = r8.metrics()
    j0 = r8.trades[0].entry_i - r8.first_signal_i if r8.trades else 0
    if not all(r8.in_pos[j0:-1]) or m8["exposure"] > 1.0:
        errs.append(f"永不卖入场后应全程持仓, 实际暴露 {m8['exposure']:.3f}")
    e_time = run("H00151", bars, Cfg(exit_rule="time", max_hold=20, cost=0.0)).metrics()["exposure"]
    if not (0 < e_time < 0.9):
        errs.append(f"time>20d 的暴露率应远低于100%, 实际 {e_time:.3f}")

    # 9) 硬止损生效: 启用后单笔最大亏损不应超过阈值+跳空容忍
    hs = 0.10
    r9 = run("H00151", bars, Cfg(exit_rule="never", hard_stop=hs, cost=0.0))
    worst = min((t.gross for t in r9.trades if t.reason.startswith("hard_stop")), default=0.0)
    if worst < -(hs + 0.12):
        errs.append(f"硬止损{hs:.0%} 却出现单笔 {worst:.1%} 的亏损(超出跳空容忍)")

    # 10) 核心底仓=100% 且永不卖 ⇒ 必须与买入持有完全相等(账务自校验)
    r10 = run("H00151", bars, Cfg(exit_rule="never", core_weight=1.0, cost=0.0003))
    if abs(r10.equity[-1] - r10.bh_curve[-1]) > 1e-9:
        errs.append(f"core_weight=1 终值 {r10.equity[-1]:.9f} != 买入持有 {r10.bh_curve[-1]:.9f}")

    # 11) 全进全出账务恒等: 期末净值 == 逐笔净收益连乘积(零核心仓/零现金利息)
    for cc in (0.0, 0.0003):
        r11 = run("H00151", bars, Cfg(exit_rule="ma_cross_up", exit_ma=250, cost=cc))
        prod = 1.0
        for t in r11.trades:
            prod *= t.exit_px * (1 - cc) / (t.entry_px * (1 + cc))
        if abs(prod - r11.equity[-1]) > 1e-9:
            errs.append(f"账务恒等式不符(cost={cc}): 连乘 {prod:.9f} vs 期末净值 {r11.equity[-1]:.9f}")
    return errs


if __name__ == "__main__":
    errs = self_test()
    print("引擎自检:", "全部通过 ✓" if not errs else f"{len(errs)} 项失败")
    for e in errs[:20]:
        print("  ✗", e)

__all__ = ["DIR", "LEVEL_RULES", "RF", "TRADING_DAYS", "Result", "Trade", "_cal_days", "align_signal"]
