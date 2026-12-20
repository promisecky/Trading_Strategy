"""科创芯片 (588200) — 复用科创50(588000) 的买卖点日期, 自身不产生信号。

核心认知:
  588000 体量最大、一级申赎数据最干净, kc50.py 的买卖点是本组最可靠的时间信号。
  588200 与它日收益相关 0.957、beta 1.18(943 个交易日), 同一批日期落在芯片上弹性
  更大。实测 2022-12-23~2026-10-16: 复用日期 +726.2%(13轮/胜61.5%/权益回撤-21.5%),
  同段日期留在 588000 自身 +387.3%, 588200 买入持有 +177.3%,
  此前 588200 落通用共振 _run_default 仅 1 笔 -20.0%。
  收益差主要来自 beta 放大而非新信息 —— 这是同一注押在更高弹性的标的上。

算法:
  1. 参考端买卖点由 router 调 kc50(含 _tp 成交额分位注入)算好后传入
  2. 按日期在 588200 收盘价上成交; 缺K线(上市前/停牌)的日期跳过
  3. 强制 BUY/SELL 交替。缺买价时跳过孤立卖单，缺卖价时持有到下一有效卖点。
"""

from __future__ import annotations

from base.analysis.strategy.reference import map_reference

CHIP_CODE = "588200"
REASON = "复用科创50信号"


def run_chip_strategy(rows: list[dict], ref_trades: list[dict]) -> dict:
    """把 588000 的买卖日期映射到 588200 的价格上。rows 须升序。"""
    return map_reference(CHIP_CODE, rows, ref_trades, REASON)
