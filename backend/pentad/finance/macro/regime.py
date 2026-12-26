"""市场四象限：沪深300 年线 × breadth60，唯一判定入口。

- danger:   沪深300 低于 MA250，且 breadth60 < 阈值（防御触发条件）
- sentiment: 沪深300 高于 MA250，但 breadth60 < 阈值（短期情绪扰动）
- recovery: 沪深300 低于 MA250，但 breadth60 ≥ 阈值（尝试复苏）
- normal:   沪深300 高于 MA250，且 breadth60 ≥ 阈值（市场正常博弈）

页面/回测只消费这个字段，不再各自从 close/MA250/breadth 推导。
"""

from __future__ import annotations

DANGER = "danger"
SENTIMENT = "sentiment"
RECOVERY = "recovery"
NORMAL = "normal"
REGIMES = (DANGER, SENTIMENT, RECOVERY, NORMAL)


def macro_regime(
    hs300_below_ma250: int | None,
    breadth60: float | None,
    threshold: float | None,
) -> str | None:
    if hs300_below_ma250 is None or breadth60 is None or threshold is None:
        return None
    above = not bool(hs300_below_ma250)
    breadth_ok = breadth60 >= threshold
    if above:
        return NORMAL if breadth_ok else SENTIMENT
    return RECOVERY if breadth_ok else DANGER
