"""牛熊判定政策：策略如何把宏观事实解释成 bull / bear（纯函数，不碰数据库）。

分层说明（三层结构，本模块属于第 3 层“策略生成”的输入解释部分）：

1. **宏观事实**（第 1 层）：``MacroDay`` 的 ``risk_condition`` / ``up_ratio_ma10`` 等，
   来自 ``fact_macro_daily``，纯事实，不含任何策略观点；
2. **日历节点**（第 2 层）：``engine/calendar.py``，机械判断轮动/允许日；
3. **策略生成**（第 3 层）：本模块 + ``decision.py`` —— “危险象限算不算熊、
   恐慌出清要不要豁免”是策略自身的进出偏好（滞回住在这里），不是市场属性。

因此本模块导出的不是“唯一的牛熊”，而是可替换的判定政策（regime policy）：
不同伴生策略注入不同政策，互不污染（例如全天候用滞回、牛攻熊空用裸危险象限）。
"""

from __future__ import annotations

from typing import Callable, Optional

from pentad.core.contracts import PANIC_EXHAUSTION_UP_RATIO, PANIC_EXIT_UP_RATIO
from pentad.finance.allweather.engine.models import BEAR, BULL, DEFENSE, MacroDay

#: 判定政策签名：(宏观事实, 上一组合状态) -> bull/bear/None（None=宏观缺失，阻断交易）。
#: Python 3.9 下类型别名运行时求值，必须用 Optional 而非 `X | None`。
RegimePolicy = Callable[[Optional[MacroDay], Optional[str]], Optional[str]]


def hysteresis_regime(macro: MacroDay | None, prev_state: str | None = None) -> str | None:
    """全天候执行口径：危险象限叠加恐慌出清滞回（35%/30%）。

    - danger 象限（risk_condition=True）外为牛市；
    - danger 内，不在防御时 ``up_ratio_ma10 <= 35%`` 视为恐慌出清、按非熊处理，
      避免在恐慌底部新开防御；
    - 已在防御中用更低的 30% 线：只有更深恐慌或危险解除才允许在偶数允许日退出防御，
      35/30 滞回带避免边界反复切换；
    - 缺少 ``up_ratio_ma10`` 时保持危险象限口径（判熊）。

    输入是当日已结算宏观 + 本策略上一状态；滞回记忆属于策略层，不写入宏观事实。
    """
    if macro is None:
        return None
    if not macro.risk_condition:
        return BULL
    if macro.up_ratio_ma10 is not None:
        threshold = PANIC_EXIT_UP_RATIO if prev_state == DEFENSE else PANIC_EXHAUSTION_UP_RATIO
        if macro.up_ratio_ma10 <= threshold:
            return BULL
    return BEAR


def raw_danger_regime(macro: MacroDay | None, prev_state: str | None = None) -> str | None:
    """裸危险象限口径：``risk_condition=True`` 即熊，无恐慌出清豁免。

    供牛攻熊空（``attack_cash``）等“熊市必须空仓”语义的策略使用：
    危险象限内无论情绪多极端都判熊，只有象限解除才恢复进攻资格。
    ``prev_state`` 仅为对齐政策签名，本口径不使用。
    """
    if macro is None:
        return None
    return BEAR if macro.risk_condition else BULL


__all__ = ["RegimePolicy", "hysteresis_regime", "raw_danger_regime"]
